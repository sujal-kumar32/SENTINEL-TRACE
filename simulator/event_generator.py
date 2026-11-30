import argparse
import os
from pathlib import Path
import time
import requests
from dotenv import load_dotenv
from scenarios import SCENARIOS
from app.services.scenarios import generate_scenario_events

load_dotenv(Path(__file__).resolve().parents[1] / "backend" / ".env")

def generate(scenario_id="A",device_id="device-alpha",source_sequence=1):
    events=generate_scenario_events(scenario_id,device_id,source_sequence)
    for event in events:
        event["timestamp"]=event["timestamp"].isoformat(timespec="seconds").replace("+00:00","Z")
    return events

def send_events(base_url,token,events):
    sent=0
    for event in events:
        response=requests.post(base_url.rstrip("/")+"/api/events",json=event,headers={"X-Ingestion-Token":token},timeout=10)
        if response.status_code in (201,409): sent+=1
        else: print("Rejected:",response.status_code,response.text)
    return sent

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--scenario","-s",choices=["A","B","C"],default="A")
    parser.add_argument("--device","-d",default="device-alpha")
    parser.add_argument("--backend",default=os.getenv("SENTINEL_BACKEND_URL","http://localhost:8000"))
    parser.add_argument("--token",default=os.getenv("SENTINEL_INGESTION_TOKEN"))
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    if not args.token:
        parser.error("Provide --token or configure SENTINEL_INGESTION_TOKEN.")
    sequence=1
    while True:
        events=generate(args.scenario,args.device,sequence)
        print(f"Sent {send_events(args.backend,args.token,events)} events")
        sequence+=len(events)
        if args.once: break
        time.sleep(10)

if __name__=="__main__": main()
