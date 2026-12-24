#!/usr/bin/env python3
"""
Scanne les appareils Bluetooth Low Energy à proximité et signale
ceux qui ressemblent à un "cat printer" (GT01, GB01, etc.).

Usage:
    python3 scan_ble.py
"""
import asyncio
from bleak import BleakScanner

KNOWN_MODELS = ("GT01", "GB01", "GB02", "GB03", "YT01", "MX05", "MX06", "MX08")


async def main():
    print("Scan BLE en cours (10 secondes)...\n")
    devices = await BleakScanner.discover(timeout=10.0)

    if not devices:
        print("Aucun appareil BLE détecté.")
        print("Vérifie que le Bluetooth du Raspberry Pi est actif :")
        print("  sudo systemctl status bluetooth")
        return

    print(f"{len(devices)} appareil(s) détecté(s) :\n")
    for d in devices:
        name = (d.name or "").upper()
        is_printer = any(model in name for model in KNOWN_MODELS)
        marker = "  <-- probablement l'imprimante" if is_printer else ""
        print(f"  {d.address}   {d.name or '(sans nom)'}{marker}")


if __name__ == "__main__":
    asyncio.run(main())