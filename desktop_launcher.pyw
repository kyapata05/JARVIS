"""Windows sign-in entry point. Relaunch the background host after an abnormal exit."""
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
import logging

ROOT = Path(__file__).resolve().parent


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,default=ROOT/"data")
    parser.add_argument("--tray-test",action="store_true")
    args=parser.parse_args()
    directory=args.data.resolve()
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/"launcher.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return
        (directory/"logs").mkdir(exist_ok=True)
        temp=directory/"temp"
        temp.mkdir(exist_ok=True)
        env={**os.environ,"TMP":str(temp),"TEMP":str(temp),"TMPDIR":str(temp)}
        logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(directory/"logs"/"launcher.log",
            maxBytes=150000,backupCount=2)],format="%(asctime)s %(levelname)s %(message)s")
        command=[sys.executable,str(ROOT/"background.py"),"--data",str(directory)]
        if args.tray_test:
            command.append("--tray-test")
        delay=1
        while True:
            start=time.monotonic()
            result=subprocess.run(command,cwd=ROOT,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode==0:
                return
            logging.warning("Desktop host exited with %s; restarting",result.returncode)
            time.sleep(delay)
            delay=1 if time.monotonic()-start>60 else min(delay*2,30)


if __name__=="__main__":
    main()
