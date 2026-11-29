#!/bin/sh
set -e

DB=/app/data/crm.db
BACKUP_DIR=/app/data/backups

mkdir -p "$BACKUP_DIR"

DEST="$BACKUP_DIR/crm_$(date +%F_%H%M).db"
sqlite3 "$DB" ".backup '$DEST'"
echo "Backup written: $DEST"

# Prune backups older than 14 days
find "$BACKUP_DIR" -name "crm_*.db" -mtime +14 -delete
echo "Old backups pruned."
