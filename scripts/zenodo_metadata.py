#!/usr/bin/env python3
"""Zenodo metadata for the ML Weft software record and the paper preprints.

The software record is made by Zenodo's GitHub integration from a release; it
reads .zenodo.json at the root of the repository. The papers are separate
preprint records uploaded by hand (or through the Zenodo API) with the metadata
this script writes, so the records always match the papers' front matter.

  python3 scripts/zenodo_metadata.py --check
      CI: .zenodo.json and CITATION.cff agree, and every paper has a PDF.
  python3 scripts/zenodo_metadata.py papers [--software-doi 10.5281/zenodo.N] [--out DIR]
      Write one deposit metadata file per paper (default: print to stdout).

Release steps are in docs/program/releasing.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from urllib.parse import urlparse
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_papers import OUT, ROOT, find_papers, pdf_name  # noqa: E402

ZENODO = ROOT / ".zenodo.json"
CITATION = ROOT / "CITATION.cff"
SOFTWARE_LICENSE = "Apache-2.0"
PAPER_LICENSE = "cc-by-4.0"
REQUIRED = ("title", "upload_type", "description", "creators", "license", "access_right")
CREATOR_KEYS = frozenset({"name", "affiliation", "orcid", "gnd"})
RELATED_KEYS = frozenset({"identifier", "relation", "resource_type", "scheme"})
# The keys this repository uses. Adding a Zenodo field means adding it here in
# the same change, so a mistyped key cannot sit beside the real one unchecked.
ZENODO_KEYS = frozenset(
    {
        "title",
        "upload_type",
        "description",
        "creators",
        "license",
        "access_right",
        "language",
        "keywords",
        "related_identifiers",
    }
)
# Relation values Zenodo accepts for a related identifier.
RELATIONS = frozenset(
    {
        "isCitedBy", "cites", "isSupplementTo", "isSupplementedBy",
        "isContinuedBy", "continues", "isDescribedBy", "describes",
        "hasMetadata", "isMetadataFor", "isNewVersionOf", "isPreviousVersionOf",
        "isPartOf", "hasPart", "isReferencedBy", "references",
        "isDocumentedBy", "documents", "isCompiledBy", "compiles",
        "isVariantFormOf", "isOriginalFormOf", "isIdenticalTo",
        "isAlternateIdentifier", "isReviewedBy", "reviews", "isDerivedFrom",
        "isSourceOf", "isRequiredBy", "requires", "isObsoletedBy", "obsoletes",
    }
)
# Person keys the CITATION.cff format defines for an author.
CFF_AUTHOR_KEYS = frozenset(
    {
        "family-names", "given-names", "name-particle", "name-suffix",
        "orcid", "affiliation", "address", "city", "region", "post-code",
        "country", "email", "tel", "fax", "website", "alias",
    }
)
DOI_RE = re.compile(r"10\.\d{4,9}/\S+")
CFF_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
ORCID_RE = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")
LANGUAGE_RE = re.compile(r"[a-z]{3}")
SOFTWARE_DOI_RE = re.compile(r"10\.5281/zenodo\.\d+")


def _no_duplicate_keys(pairs: list) -> dict:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def load_zenodo() -> dict:
    # A duplicate key would silently keep the last value and hide the first.
    return json.loads(
        ZENODO.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys
    )


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that fails on a duplicate mapping key at any level."""


def _construct_unique_mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        if isinstance(key_node, yaml.ScalarNode) and key_node.tag != "tag:yaml.org,2002:merge":
            if key_node.value in seen:
                raise yaml.YAMLError(
                    f"duplicate key {key_node.value!r} at line {key_node.start_mark.line + 1}"
                )
            seen.add(key_node.value)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def _non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _orcid_check_digit_ok(orcid: str) -> bool:
    digits = orcid.replace("-", "")
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    remainder = (12 - total % 11) % 11
    return ("X" if remainder == 10 else str(remainder)) == digits[-1]


def _keyword_errors(keywords: object, where: str) -> list[str]:
    if not (
        isinstance(keywords, list)
        and keywords
        and all(_non_empty_string(k) for k in keywords)
    ):
        return [f"{where}: 'keywords' must be a non-empty list of non-empty strings"]
    errors = []
    if any(k != k.strip() for k in keywords):
        errors.append(f"{where}: 'keywords' entries must not hold padding spaces")
    folded = [k.strip().casefold() for k in keywords]
    if len(set(folded)) != len(folded):
        errors.append(f"{where}: 'keywords' holds a duplicate entry")
    return errors


def _creator_names(meta: dict, errors: list[str]) -> list[str] | None:
    creators = meta.get("creators")
    if not isinstance(creators, list) or not creators:
        errors.append(".zenodo.json: 'creators' must be a non-empty list")
        return None
    names = []
    for i, creator in enumerate(creators):
        if not isinstance(creator, dict) or not _non_empty_string(creator.get("name")):
            errors.append(f".zenodo.json: creators[{i}] needs a non-empty 'name'")
            return None
        unknown = sorted(set(creator) - CREATOR_KEYS)
        if unknown:
            errors.append(f".zenodo.json: creators[{i}] has unknown key(s) {unknown}")
            return None
        if "orcid" in creator and not (
            isinstance(creator["orcid"], str)
            and ORCID_RE.fullmatch(creator["orcid"])
            and _orcid_check_digit_ok(creator["orcid"])
        ):
            errors.append(
                f".zenodo.json: creators[{i}] 'orcid' must look like 0000-0002-1825-0097 "
                "with a valid check digit"
            )
            return None
        for key in ("affiliation", "gnd"):
            if key in creator and not _non_empty_string(creator[key]):
                errors.append(f".zenodo.json: creators[{i}] '{key}' must be a non-empty string")
                return None
        names.append(creator["name"])
    return names


def _author_names(cff: dict, errors: list[str]) -> list[str] | None:
    authors = cff.get("authors")
    if not isinstance(authors, list) or not authors:
        errors.append("CITATION.cff: 'authors' must be a non-empty list")
        return None
    names = []
    for i, author in enumerate(authors):
        if (
            not isinstance(author, dict)
            or not _non_empty_string(author.get("family-names"))
            or not _non_empty_string(author.get("given-names"))
        ):
            errors.append(
                f"CITATION.cff: authors[{i}] needs non-empty 'family-names' and 'given-names'"
            )
            return None
        unknown = sorted(set(author) - CFF_AUTHOR_KEYS)
        if unknown:
            errors.append(f"CITATION.cff: authors[{i}] has unknown key(s) {unknown}")
            return None
        if "orcid" in author:
            orcid = author["orcid"]
            prefix = "https://orcid.org/"
            bare = orcid[len(prefix):] if isinstance(orcid, str) and orcid.startswith(prefix) else ""
            if not (ORCID_RE.fullmatch(bare) and _orcid_check_digit_ok(bare)):
                errors.append(
                    f"CITATION.cff: authors[{i}] 'orcid' must look like "
                    "https://orcid.org/0000-0002-1825-0097 with a valid check digit"
                )
                return None
        names.append(f"{author['family-names']}, {author['given-names']}")
    return names


def check() -> list[str]:
    errors = []
    try:
        meta = load_zenodo()
    except (OSError, ValueError) as e:
        meta = {}
        errors.append(f".zenodo.json: cannot read it ({e})")
    if not isinstance(meta, dict):
        errors.append(".zenodo.json: top level must be an object")
        meta = {}
    unknown = sorted(set(meta) - ZENODO_KEYS - {"version"})
    if unknown:
        errors.append(f".zenodo.json: unknown key(s) {unknown}")
    for key in REQUIRED:
        if key not in meta:
            errors.append(f".zenodo.json: missing '{key}'")
    for key in ("title", "description"):
        if key in meta and not _non_empty_string(meta[key]):
            errors.append(f".zenodo.json: '{key}' must be a non-empty string")
    if meta.get("upload_type") != "software":
        errors.append(".zenodo.json: upload_type must be 'software'")
    if meta.get("license") != SOFTWARE_LICENSE:
        errors.append(f".zenodo.json: license must be {SOFTWARE_LICENSE} (LICENSE)")
    if meta.get("access_right") != "open":
        errors.append(".zenodo.json: access_right must be 'open'")
    if "version" in meta:
        errors.append(".zenodo.json: leave 'version' out; Zenodo takes it from the release tag")
    zen_names = _creator_names(meta, errors) if "creators" in meta else None
    if "language" in meta and not (
        isinstance(meta["language"], str) and LANGUAGE_RE.fullmatch(meta["language"])
    ):
        errors.append(".zenodo.json: 'language' must be a three-letter code like 'eng'")
    if "keywords" in meta:
        errors.extend(_keyword_errors(meta["keywords"], ".zenodo.json"))
    if "related_identifiers" in meta:
        related = meta["related_identifiers"]
        if not isinstance(related, list) or not related:
            errors.append(".zenodo.json: 'related_identifiers' must be a non-empty list")
        else:
            for i, entry in enumerate(related):
                if not isinstance(entry, dict):
                    errors.append(f".zenodo.json: related_identifiers[{i}] must be an object")
                    continue
                unknown = sorted(set(entry) - RELATED_KEYS)
                if unknown:
                    errors.append(
                        f".zenodo.json: related_identifiers[{i}] has unknown key(s) {unknown}"
                    )
                for key in ("identifier", "relation", "scheme"):
                    if not _non_empty_string(entry.get(key)):
                        errors.append(
                            f".zenodo.json: related_identifiers[{i}] needs a non-empty '{key}'"
                        )
                identifier = entry.get("identifier")
                if isinstance(identifier, str) and any(ch.isspace() for ch in identifier):
                    errors.append(
                        f".zenodo.json: related_identifiers[{i}] 'identifier' holds whitespace"
                    )
                if "resource_type" in entry and not _non_empty_string(entry["resource_type"]):
                    errors.append(
                        f".zenodo.json: related_identifiers[{i}] 'resource_type' must be a non-empty string"
                    )
                relation = entry.get("relation")
                if _non_empty_string(relation) and relation not in RELATIONS:
                    errors.append(
                        f".zenodo.json: related_identifiers[{i}] 'relation' {relation!r} "
                        "is not a relation Zenodo accepts"
                    )
                scheme = entry.get("scheme")
                if _non_empty_string(identifier) and scheme == "url":
                    parsed = urlparse(identifier)
                    if parsed.scheme not in ("http", "https") or not parsed.netloc:
                        errors.append(
                            f".zenodo.json: related_identifiers[{i}] 'identifier' must be "
                            "an http or https URL with a host when 'scheme' is 'url'"
                        )
                elif _non_empty_string(identifier) and scheme == "doi":
                    if not DOI_RE.fullmatch(identifier):
                        errors.append(
                            f".zenodo.json: related_identifiers[{i}] 'identifier' must "
                            "look like a DOI when 'scheme' is 'doi'"
                        )

    try:
        cff = yaml.load(CITATION.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as e:
        cff = {}
        errors.append(f"CITATION.cff: cannot read it ({e})")
    if not isinstance(cff, dict):
        errors.append("CITATION.cff: top level must be a mapping")
        cff = {}
    if not (
        _non_empty_string(cff.get("cff-version"))
        and CFF_VERSION_RE.fullmatch(cff["cff-version"])
    ):
        errors.append("CITATION.cff: 'cff-version' must look like 1.2.0")
    if "keywords" in cff:
        errors.extend(_keyword_errors(cff["keywords"], "CITATION.cff"))
    if not _non_empty_string(cff.get("message")):
        errors.append("CITATION.cff: 'message' must be a non-empty string")
    if "type" in cff and cff["type"] != "software":
        errors.append("CITATION.cff: type must be 'software'")
    if cff.get("license") != SOFTWARE_LICENSE:
        errors.append(f"CITATION.cff: license must be {SOFTWARE_LICENSE}")
    if not _non_empty_string(cff.get("title")) or cff.get("title") != meta.get("title"):
        errors.append("CITATION.cff and .zenodo.json: titles differ")
    cff_names = _author_names(cff, errors)
    if cff_names is not None and zen_names is not None and cff_names != zen_names:
        errors.append(f"creators differ: CITATION.cff {cff_names} vs .zenodo.json {zen_names}")

    for p in find_papers():
        pdf = OUT / p["slug"] / pdf_name(p)
        if not pdf.is_file():
            errors.append(f"paper {p['number']}: no PDF at {pdf.relative_to(ROOT)}")
    return errors


def abstract_html(markdown: str) -> str:
    """The front-matter abstract as the simple HTML Zenodo accepts."""
    paragraphs = []
    for block in re.split(r"\n\s*\n", markdown.strip()):
        if not block.strip():
            continue
        text = html.escape(" ".join(block.split()), quote=False)
        # Code spans and escaped asterisks stay literal: hold them aside while
        # the emphasis rules run, then put them back.
        held: list[str] = []

        def hold(value: str) -> str:
            held.append(value)
            return f"\x00{len(held) - 1}\x00"

        text = re.sub(r"`([^`]+)`", lambda m: hold(f"<code>{m.group(1)}</code>"), text)
        text = text.replace("\\*", hold("*"))
        text = re.sub(r"\$([^$]+)\$", r"\1", text)  # Zenodo shows no maths; inline symbols read fine bare

        def link(match: re.Match) -> str:
            label, href = match.group(1), match.group(2)
            parsed = urlparse(href)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return match.group(0)
            return f'<a href="{href.replace(chr(34), "&quot;")}">{label}</a>'

        text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
        text = re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], text)
        paragraphs.append(f"<p>{text}</p>")
    return "".join(paragraphs)


def paper_record(p: dict, creators: list[dict], software_doi: str | None) -> dict:
    if software_doi is not None and not (
        isinstance(software_doi, str) and SOFTWARE_DOI_RE.fullmatch(software_doi)
    ):
        raise ValueError(
            f"software DOI must look like 10.5281/zenodo.1234567, got {software_doi!r}"
        )
    if isinstance(p["date"], dt.datetime):
        date = p["date"].date()
    elif isinstance(p["date"], dt.date):
        date = p["date"]
    else:
        date = dt.date.fromisoformat(str(p["date"]))
    url = f"https://w3ft.org/papers/{p['slug']}/"
    related = [
        {"identifier": url, "relation": "isVariantFormOf", "resource_type": "publication-preprint", "scheme": "url"},
        {
            "identifier": f"https://github.com/Moissanite-Labs/weft/tree/{p['commit']}",
            "relation": "references",
            "resource_type": "software",
            "scheme": "url",
        },
    ]
    if software_doi:
        related.append(
            {"identifier": software_doi, "relation": "isSupplementedBy", "resource_type": "software", "scheme": "doi"}
        )
    return {
        "upload_type": "publication",
        "publication_type": "preprint",
        "title": f"{p['title']}: {p['subtitle']}",
        "creators": creators,
        "description": abstract_html(p["abstract"]),
        "publication_date": date.isoformat(),
        "version": str(p["version"]),
        "language": "eng",
        "access_right": "open",
        "license": PAPER_LICENSE,
        "keywords": list(p.get("keywords", [])),
        "related_identifiers": related,
        "notes": (
            f"ML Weft Paper {p['number']}, version {p['version']}. Describes repository commit {p['commit']}. "
            f"Evidence status: {p['status']}"
        ),
        "_file": str((OUT / p["slug"] / pdf_name(p)).relative_to(ROOT)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=("papers",))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--software-doi", help="the software record's concept DOI, once minted")
    parser.add_argument("--out", type=Path, help="directory for one JSON file per paper")
    args = parser.parse_args()
    if args.check and args.command:
        parser.error("--check and papers cannot be combined")
    if not args.command and (args.software_doi or args.out):
        parser.error("--software-doi and --out need the papers command")

    if args.check or not args.command:
        errors = check()
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        if not errors:
            print("zenodo metadata: ok")
        return 1 if errors else 0

    errors = check()
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    creators = load_zenodo()["creators"]
    records = {p["slug"]: paper_record(p, creators, args.software_doi) for p in find_papers()}
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for slug, record in records.items():
            (args.out / f"{slug}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            print(args.out / f"{slug}.json")
    else:
        print(json.dumps(records, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
