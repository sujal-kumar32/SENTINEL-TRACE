import argparse
import os
import time
import uuid
from datetime import datetime, timezone
import requests
from dotenv import load_dotenv
from scenarios import SCENARIOS

load_dotenv()

def utc_now(): return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")

def generate(scenario_id="A",device_id="device-alpha",source_sequence=1):
    scenario=SCENARIOS[scenario_id]
    events=[]
    for index,(event_type,severity,username,ip,description,category) in enumerate(scenario["events"],start=source_sequence):
        events.append({
          "event_id":str(uuid.uuid4()),"scenario_id":scenario_id,"device_id":device_id,
          "source_id":f"{device_id}-sensor","source_type":"synthetic_endpoint","source_sequence":index,
          "timestamp":utc_now(),"event_type":event_type,"severity":severity,"username":username,
          "session_id":f"session-{uuid.uuid4().hex[:8]}","source_ip":ip,"description":description,
          "metadata":{"category":category,"simulated":True},"synthetic":True
        })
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
    parser.add_argument("--token",default=os.getenv("SENTINEL_INGESTION_TOKEN","sentinel-demo-token"))
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    sequence=1
    while True:
        events=generate(args.scenario,args.device,sequence)
        print(f"Sent {send_events(args.backend,args.token,events)} events")
        sequence+=len(events)
        if args.once: break
        time.sleep(10)

if __name__=="__main__": main()
