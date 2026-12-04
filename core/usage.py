import time
from datetime import datetime, timezone


class Usage:
    def __init__(self,store,limits):
        self.store,self.limits=store,limits

    def reserve(self,service):
        now=time.time()
        with self.store.write() as db:
            if service in self.limits:
                midnight=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
                count=db.execute("SELECT count(*) FROM usage_log WHERE service=? AND timestamp>=?",(service,midnight)).fetchone()[0]
                if count>=self.limits[service]:
                    return None
            return db.execute("INSERT INTO usage_log(timestamp,service,outcome) VALUES(?,?,'requested')",(now,service)).lastrowid

    def finish(self,record,outcome):
        with self.store.write() as db:
            db.execute("UPDATE usage_log SET outcome=? WHERE id=?",(outcome,record))
