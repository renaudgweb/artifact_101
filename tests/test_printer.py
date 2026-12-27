#!/usr/bin/env python3
"""
Contrôle de l'envoi à la TM-T88III, sans imprimante ni papier.

Une fausse liaison série répond aux demandes d'état, et le flux reçu est déroulé
comme le ferait l'imprimante : un octet qui n'est ni une commande connue ni une
donnée d'image sortirait en caractère parasite. Il fait échouer le test, sauf si
une réinitialisation l'efface avant qu'il ne s'imprime.

    python -m tests.test_printer
"""
import fcntl
import os
import tempfile
import termios
import threading
import time

from PIL import Image

from machine import field_note, printer
import tm88

# réponses à DLE EOT : bits fixes seuls, puis chaque anomalie
OK, COVER, ERROR, PAPER_OUT = 0x12, 0x12 | 0x04, 0x12 | 0x40, 0x12 | 0x60
READY = (OK, OK)             # une lecture d'état = DLE EOT 2 puis DLE EOT 4


class FakePort:
    """Remplace serial.Serial. `states` : réponses successives à DLE EOT."""
    dsr, cts = True, False

    def __init__(self, *states, unplugged_after=None):
        self.states, self.unplugged_after = list(states), unplugged_after
        self.received, self.answer = b"", b""

    def write(self, data):
        if data.startswith(b"\x10\x04"):
            self.answer = bytes([self.states.pop(0)]) if self.states else b""
        else:
            self.received += data

    def read(self, _size):
        return self.answer

    def reset_input_buffer(self):
        self.answer = b""

    def flush(self):
        if self.unplugged_after and len(self.received) > self.unplugged_after:
            raise termios.error(5, "Input/output error")

    def close(self):
        pass


def decode(stream, pending=0):
    """Déroule le flux ESC/POS. Renvoie (données d'image, papier coupé).

    `pending` : octets qu'une bande interrompue attend encore et avale d'abord.
    """
    rows, stray, cut, i, loaded = b"", b"", False, pending, None
    while i < len(stream):
        if stream[i] == 0:                              # nul hors commande
            i += 1
        elif stream.startswith(b"\x1b@", i):            # réinitialise
            stray, i = b"", i + 2
        elif stream[i:i + 2] in (b"\x1bt", b"\x1ba"):   # page de code, alignement
            i += 3
        elif stream.startswith(b"\x1d*", i):            # charge une tranche
            width, height = stream[i + 2], stream[i + 3]
            assert width * height <= 1536, "tranche trop grande pour l'imprimante"
            size = width * height * 8
            loaded = Image.frombytes("1", (height * 8, width * 8),
                                     stream[i + 4:i + 4 + size])
            i += 4 + size
        elif stream.startswith(b"\x1d/\x00", i):        # l'imprime d'un seul élan
            assert not stray, f"caractères parasites {stray[:20]}"
            rows += loaded.transpose(Image.Transpose.TRANSPOSE).tobytes()
            i += 3
        elif stream.startswith(b"\x1dVB\x00", i):       # avance et coupe
            cut, i = True, i + 4
        else:
            stray, i = stray + stream[i:i + 1], i + 1
    assert not stray, f"caractères parasites {stray[:20]}"
    return rows, cut


def send(path, port):
    tm88.serial.Serial = lambda *_a, **_k: port
    printer.print_image(path, baud=10**9)    # vitesse fictive : aucune attente


def expect_error(word, call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except printer.ErreurImprimante as exc:
        assert word in str(exc), exc
    else:
        raise AssertionError(f"erreur attendue : {word}")


def main():
    path = os.path.join(tempfile.mkdtemp(), "card.png")
    field_note.render_card(field_note.load_json("sample_artifact.json"), path)
    # Pillow : 1 = blanc ; ESC/POS : 1 = noir. Du blanc complète la dernière tranche
    card = Image.open(path)
    pixels = bytes(b ^ 0xFF for b in card.tobytes()) + bytes(-card.height % 8 * 64)

    # port absent : à tester avec le vrai pyserial, avant de le remplacer
    expect_error("inutilisable", printer.print_image, path, "/dev/ttyINEXISTANT")

    port = FakePort(*READY, *READY)
    send(path, port)
    assert decode(port.received) == (pixels, True), "fiche altérée ou non coupée"

    # hauteur quelconque : complétée par du blanc ; tout noir : aucune bonne coupe
    other = os.path.join(os.path.dirname(path), "other.png")
    for image in (card.crop((0, 0, 512, 301)), Image.new("1", (512, 999))):
        image.save(other)
        ink = bytes(b ^ 0xFF for b in image.tobytes())
        port = FakePort(*READY, *READY)
        send(other, port)
        assert decode(port.received) == (ink + bytes(-image.height % 8 * 64), True)
    port = FakePort(*READY, *READY)
    send(path, port)

    # après une fiche interrompue, la suivante doit sortir intacte
    for pending in (1, 2, 3, 4, 8, 5000, tm88.BANDE * tm88.LARGEUR // 8):
        assert decode(port.received, pending) == (pixels, True), pending

    # imprimante indisponible : rien ne doit partir sur le papier
    for word, states in (("Pas de réponse", ()), ("Capot", (COVER, OK)),
                         ("papier", (OK, PAPER_OUT)), ("ERROR", (ERROR, OK))):
        port = FakePort(*states)
        expect_error(word, send, path, port)
        assert b"\x1d*" not in port.received, word

    # une autre fiche s'imprime : celle-ci attend qu'elle ait fini
    token = os.open(printer.__file__, os.O_RDONLY)
    fcntl.flock(token, fcntl.LOCK_EX)
    port = FakePort(*READY, *READY)
    second = threading.Thread(target=send, args=(path, port))
    second.start()
    time.sleep(0.3)
    assert not port.received, "deux fiches se mélangent"
    os.close(token)
    second.join(10)
    assert decode(port.received) == (pixels, True)

    # panne en cours d'impression
    expect_error("papier", send, path, FakePort(*READY, OK, PAPER_OUT))
    expect_error("inutilisable", send, path,
                 FakePort(*READY, unplugged_after=20000))
    print("printer : tout est bon")


if __name__ == "__main__":
    main()
