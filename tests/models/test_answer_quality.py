"""Tests for answers apps can read and trust: size, repeats, missing entries,
and links to each entry's own database (December 2026 hands-on testing)."""

from ebisearch_mcp.models.answer_size import (
    answer_chars,
    fit_cross_references,
    fit_global_search,
    fit_multi_search,
)
from ebisearch_mcp.models.cross_references import (
    CrossReferencesResult,
    EntryLinks,
    target_links_from_ebi,
)
from ebisearch_mcp.models.curies import curie_url
from ebisearch_mcp.models.entries import EBIEntry, build_entry, cite_note
from ebisearch_mcp.models.global_search import DomainHits, GlobalSearchResult
from ebisearch_mcp.models.multi_search import MultiSearchResult, domain_result_from_ebi


def _ebi_entries(n: int, text_chars: int = 2_000) -> list[dict]:
    return [
        {"id": f"PXD{i:06d}", "fields": {"description": ["x" * text_chars]}}
        for i in range(n)
    ]


def _multi(n: int, start: int = 0) -> MultiSearchResult:
    domain = domain_result_from_ebi(
        "pride",
        "PRIDE",
        {"description": "Description"},
        {"hitCount": 1_000, "entries": _ebi_entries(n)},
        start=start,
        size=n,
        text_max_chars=5_000,
    )
    return MultiSearchResult(
        query="breast cancer",
        entries_per_domain=n,
        results=[domain],
        failures=[],
        notes=[],
    )


# ---------- 1. Answers small enough for apps ----------


def test_a_small_answer_is_left_as_it_is() -> None:
    result = _multi(3)

    assert fit_multi_search(result, 30_000) is result


def test_a_big_answer_leaves_entries_out_and_continues_where_it_stops() -> None:
    result = _multi(25, start=50)
    assert answer_chars(result) > 30_000

    fitted = fit_multi_search(result, 30_000)

    domain = fitted.results[0]
    assert answer_chars(fitted) <= 30_000
    assert 1 <= domain.returned < 25
    assert domain.returned == len(domain.entries)
    # The next call starts at the first entry left out.
    assert domain.next_start == 50 + domain.returned
    assert "left out" in fitted.notes[-1]
    # The cached original is unchanged.
    assert result.results[0].returned == 25


def test_every_domain_keeps_at_least_one_entry() -> None:
    fitted = fit_multi_search(_multi(25), 5_000)

    assert fitted.results[0].returned == 1


def _xrefs(references: list[dict], count: int, size: int) -> CrossReferencesResult:
    target = target_links_from_ebi(
        "pdbe",
        {"entries": [{"referenceCount": count, "references": references}]},
        start=0,
        size=size,
        text_max_chars=5_000,
    )
    return CrossReferencesResult(
        domain="uniprot",
        target_domain="pdbe",
        target_domain_name="PDBe",
        field_descriptions={},
        results=[EntryLinks(id="P38398", linked_domains=[], target=target)],
        not_found=[],
        failures=[],
        notes=[],
    )


def test_big_cross_references_continue_at_the_right_place_despite_repeats() -> None:
    references = [
        {"id": f"{i}abc", "fields": {"description": ["x" * 2_000]}} for i in range(40)
    ]
    # A repeat early on: EBI Search's positions and ours differ by one after it.
    references.insert(1, references[0])

    fitted = fit_cross_references(_xrefs(references, 100, 41), 30_000)

    target = fitted.results[0].target
    assert answer_chars(fitted) <= 30_000
    kept = target.returned
    # Entry number `kept` (counting from 0) is at position kept + 1 in EBI
    # Search's list, because of the repeat.
    assert target.next_start == kept + 1
    assert "next_start" in fitted.notes[-1]


def test_a_long_domain_list_keeps_every_domain_with_shorter_descriptions() -> None:
    domains = [
        DomainHits(
            id=f"domain{i}",
            name=f"Domain {i}",
            description="A long description of what this domain holds. " * 5,
            hit_count=100,
            category="Proteins",
        )
        for i in range(150)
    ]
    result = GlobalSearchResult(
        query="protein",
        counts_available=True,
        notes=[],
        total_hits=15_000,
        domains_with_hits=150,
        domains=domains,
        unavailable_domains=[],
    )
    assert answer_chars(result) > 30_000

    fitted = fit_global_search(result, 30_000)

    assert answer_chars(fitted) <= 30_000
    assert len(fitted.domains) == 150
    assert len(fitted.domains[0].description) < len(domains[0].description)
    assert "shortened" in fitted.notes[-1]


# ---------- 2. Repeats, and entries EBI Search did not send ----------


def test_repeated_links_are_shown_once_and_counted_once() -> None:
    ids = ["3pxa", "1jm7", "3pxa", "3pxa", "1jnx"]
    result = _xrefs([{"id": i} for i in ids], count=5, size=50)

    target = result.results[0].target
    assert [e.id for e in target.linked_entries] == ["3pxa", "1jm7", "1jnx"]
    assert (target.returned, target.repeats_removed) == (3, 2)
    # The whole list is here, so the count is exact.
    assert target.total_linked == 3


def test_links_counted_but_not_sent_make_the_answer_partial() -> None:
    result = _xrefs([{"id": "EMD-23591"}], count=5, size=10)

    target = result.results[0].target
    assert target.not_sent == 4
    assert target.next_start is None
    assert result.is_partial()


def test_a_full_page_with_more_to_come_is_not_missing_anything() -> None:
    result = _xrefs([{"id": f"{i}abc"} for i in range(10)], count=50, size=10)

    target = result.results[0].target
    assert (target.next_start, target.not_sent) == (10, 0)
    assert not result.is_partial()


# ---------- 3. Links to each entry's own database ----------


def test_entries_link_to_their_own_database_through_their_curie() -> None:
    entry = build_entry("uniprot", EBIEntry(id="GFP_AEQVI", acc="P42212"))

    assert entry.database_url == "https://identifiers.org/uniprot:P42212"


def test_bioregistry_only_prefixes_link_through_bioregistry() -> None:
    entry = build_entry("proteomes", EBIEntry(id="UP000240834"))

    assert entry.database_url == "https://bioregistry.io/uniprot.proteome:UP000240834"


def test_entries_without_a_curie_have_no_database_link() -> None:
    assert build_entry("europepmc", EBIEntry(id="27325824")).database_url is None
    assert curie_url(None) is None


def test_the_citation_example_uses_the_database_link() -> None:
    note = cite_note(
        "UniProtKB",
        "P42212",
        "https://www.ebi.ac.uk/ebisearch/search?query=P42212&db=uniprot",
        "https://identifiers.org/uniprot:P42212",
    )

    assert "(https://identifiers.org/uniprot:P42212)" in note
    assert "exactly as given" in note
