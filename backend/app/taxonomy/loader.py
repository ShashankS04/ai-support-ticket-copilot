"""Load a taxonomy YAML into the versioned `taxonomy` DB table (PRD 5.3).

Usage:
    ticket-taxonomy load [path]     # load YAML (default: TAXONOMY_CONFIG_PATH) into DB
    ticket-taxonomy show            # print the currently active taxonomy

Loading is idempotent per version: rows for the loaded version are replaced, that
version is marked active, and all other versions are deactivated so exactly one
taxonomy is live at a time.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import TaxonomyEntry, TaxonomyKind
from app.logging import configure_logging, get_logger
from app.taxonomy.schema import TaxonomyConfig

log = get_logger(__name__)


def read_config(path: str | Path) -> TaxonomyConfig:
    """Read and validate a taxonomy YAML file."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return TaxonomyConfig.model_validate(raw)


def load_into_db(config: TaxonomyConfig, session: Session) -> int:
    """Replace rows for config.version, activate it, deactivate all others.

    Returns the number of rows written.
    """
    # Deactivate every existing version first.
    session.execute(update(TaxonomyEntry).values(is_active=False))
    # Drop any prior rows for this exact version so re-loading is clean.
    session.execute(delete(TaxonomyEntry).where(TaxonomyEntry.version == config.version))

    rows: list[TaxonomyEntry] = []
    for category in config.categories:
        rows.append(
            TaxonomyEntry(
                version=config.version,
                kind=TaxonomyKind.category,
                category_id=category.id,
                label=category.label,
                description=category.description,
                is_active=True,
            )
        )
    for urgency in config.urgency_levels:
        rows.append(
            TaxonomyEntry(
                version=config.version,
                kind=TaxonomyKind.urgency,
                urgency_id=urgency.id,
                sla_hours=urgency.sla_hours,
                escalation_required=urgency.escalation_required,
                is_active=True,
            )
        )

    session.add_all(rows)
    session.commit()
    return len(rows)


def load_active_taxonomy(session: Session) -> TaxonomyConfig | None:
    """Reconstruct the active TaxonomyConfig from the DB, or None if none loaded."""
    active = session.execute(
        select(TaxonomyEntry).where(TaxonomyEntry.is_active.is_(True))
    ).scalars().all()
    if not active:
        return None

    version = active[0].version
    categories = [
        {"id": e.category_id, "label": e.label, "description": e.description}
        for e in active
        if e.kind == TaxonomyKind.category
    ]
    urgency_levels = [
        {
            "id": e.urgency_id,
            "sla_hours": e.sla_hours,
            "escalation_required": e.escalation_required,
        }
        for e in active
        if e.kind == TaxonomyKind.urgency
    ]
    return TaxonomyConfig(
        version=version,
        client="active",
        categories=categories,
        urgency_levels=urgency_levels,
    )


def main() -> None:
    configure_logging()
    settings = get_settings()
    args = sys.argv[1:]
    command = args[0] if args else "load"

    if command == "load":
        path = args[1] if len(args) > 1 else settings.taxonomy_config_path
        config = read_config(path)
        with SessionLocal() as session:
            count = load_into_db(config, session)
        log.info(
            "taxonomy.loaded",
            path=str(path),
            version=config.version,
            client=config.client,
            rows=count,
        )
    elif command == "show":
        with SessionLocal() as session:
            config = load_active_taxonomy(session)
        if config is None:
            log.warning("taxonomy.none_active")
        else:
            log.info(
                "taxonomy.active",
                version=config.version,
                categories=config.category_ids,
                urgency=config.urgency_ids,
            )
    else:
        log.error("taxonomy.unknown_command", command=command)
        sys.exit(2)


if __name__ == "__main__":
    main()
