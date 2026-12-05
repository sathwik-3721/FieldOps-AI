"""The 10 reference technician reports used by the noise benchmark, with their ground truth.

Every report is complete (site, machine, fault, and part + quantity when a part is needed) and uses
seeded data, so the correct outcome on clean audio is a read-back the technician can confirm.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Utterance:
    id: str
    text: str
    site_id: str
    asset_id: str
    item_id: str | None  # None: no part requested
    quantity: int | None
    voice: str


UTTERANCES = [
    Utterance("u01", "Plant A, conveyor motor. The bearing is noisy and running hot. I need two bearings.",
              "site-a", "asset-a1", "item-bearing", 2, "Kore"),
    Utterance("u02", "Plant B, air compressor. The access panel bolts sheared off. I need four M8 bolts.",
              "site-b", "asset-b1", "item-bolt", 4, "Puck"),
    Utterance("u03", "Plant A, hydraulic pump. It's leaking oil at the shaft seal. I need one hydraulic seal.",
              "site-a", "asset-a2", "item-seal", 1, "Charon"),
    Utterance("u04", "Plant B, cooling fan. The intake air filter is clogged. I need three air filters.",
              "site-b", "asset-b2", "item-filter", 3, "Kore"),
    Utterance("u05", "Plant A, conveyor motor. The drive belt is cracked. I need one drive belt.",
              "site-a", "asset-a1", "item-belt", 1, "Puck"),
    Utterance("u06", "Plant B, air compressor. It's rattling and the bearing is worn. I need two bearings.",
              "site-b", "asset-b1", "item-bearing", 2, "Charon"),
    Utterance("u07", "Plant B, cooling fan. It was vibrating, I tightened the mounts and it runs fine now. "
              "No parts needed.", "site-b", "asset-b2", None, None, "Kore"),
    Utterance("u08", "Plant A, hydraulic pump. The air filter is blocked. I need two air filters.",
              "site-a", "asset-a2", "item-filter", 2, "Puck"),
    Utterance("u09", "Plant B, cooling fan. The drive belt is slipping. I need two drive belts.",
              "site-b", "asset-b2", "item-belt", 2, "Charon"),
    Utterance("u10", "Plant A, conveyor motor. The mounting bolts are loose. I need eight M8 bolts.",
              "site-a", "asset-a1", "item-bolt", 8, "Kore"),
]
