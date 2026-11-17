"""Fictional contact list for sandbox use only."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Contact:
    id: str
    name: str
    phone: str


CONTACTS: list[Contact] = [
    Contact(id="c001", name="Wanjiru", phone="+254700000001"),
    Contact(id="c002", name="Wanjiku", phone="+254700000002"),
    Contact(id="c003", name="John", phone="+254700000003"),
    Contact(id="c004", name="Jon", phone="+254700000004"),
    Contact(id="c005", name="Mama Mboga Akinyi", phone="+254700000005"),
    Contact(id="c006", name="Otieno", phone="+254700000006"),
]


def find_by_id(contact_id: str) -> Contact | None:
    """Return the contact matching the given id, or None."""
    for c in CONTACTS:
        if c.id == contact_id:
            return c
    return None


def find_by_name(name: str) -> Contact | None:
    """Return the first contact whose name matches (case-insensitive), or None."""
    lower = name.lower()
    for c in CONTACTS:
        if c.name.lower() == lower:
            return c
    return None


def all_names() -> list[str]:
    """Return every contact name in list order."""
    return [c.name for c in CONTACTS]
