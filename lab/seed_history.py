import csv, os, sqlite3
from recorder import db_open
here=os.path.dirname(__file__)
db=db_open(os.path.join(here,"data.db"))
for fname,iv in [("../data/hype_1h.csv","1h"),("../data/hype_1d.csv","1d")]:
    p=os.path.join(here,fname)
    n=0
    with open(p) as f:
        for r in csv.DictReader(f):
            db.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)",
                       ("HYPE",iv,int(r["ts"]),float(r["open"]),float(r["high"]),float(r["low"]),float(r["close"]),float(r["volume"])))
            n+=1
    db.commit(); print(f"seeded {iv}: {n} bars")
