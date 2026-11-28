from trader import DB
# Read only; do NOT instantiate Ledger (would mark an open position unresolved).
import sqlite3,json
c=sqlite3.connect('file:'+DB+'?mode=ro',uri=True)
c.row_factory=sqlite3.Row
print(json.dumps([dict(r) for r in c.execute('SELECT id,opened,closed,reason,exit,net FROM trades ORDER BY opened DESC LIMIT 50')],indent=2))
