"""Tests for pesaguard.contacts."""

import pytest

from pesaguard.contacts import CONTACTS, all_names, find_by_id, find_by_name


def test_all_contacts_present():
    names = all_names()
    assert "Wanjiru" in names
    assert "Wanjiku" in names
    assert "John" in names
    assert "Jon" in names
    assert "Mama Mboga Akinyi" in names
    assert "Otieno" in names
    assert len(names) == 6


def test_find_by_id_found():
    c = find_by_id("c001")
    assert c is not None
    assert c.name == "Wanjiru"


def test_find_by_id_missing():
    assert find_by_id("x999") is None


def test_find_by_name_case_insensitive():
    c = find_by_name("wanjiru")
    assert c is not None
    assert c.id == "c001"


def test_find_by_name_missing():
    assert find_by_name("Nobody") is None


def test_near_duplicates_distinct():
    john = find_by_name("John")
    jon = find_by_name("Jon")
    assert john is not None
    assert jon is not None
    assert john.id != jon.id


def test_phones_are_sandbox():
    for c in CONTACTS:
        assert c.phone.startswith("+254")
