"""Send ordinary sample traffic to the local checkout gateway. Standard library only."""
import argparse
import json
import random
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

GATEWAY = "http://127.0.0.1:8000"
RESTAURANTS = ["rest_burger", "rest_pizza", "rest_biryani", "rest_sushi"]
ITEMS = ["burger", "fries", "pizza", "cola", "biryani", "naan"]

def send(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(GATEWAY + path, data=data, headers={"Content-Type":"application/json","Authorization":"Bearer mock-token"})
    try:
        with urlopen(req,timeout=12) as response:
            response.read()
            return str(response.status)
    except HTTPError as exc:
        exc.close()
        return str(exc.code)
    except (URLError,TimeoutError):
        return "gateway unavailable"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=0, help="Number of sample orders. Zero runs until Ctrl+C.")
    args=parser.parse_args()
    if args.count<0:parser.error("--count must be zero or positive")
    print("Sending sample traffic to "+GATEWAY+". Press Ctrl+C to stop.",flush=True)
    count=0
    try:
        while not args.count or count<args.count:
            order={"user_id":"user_"+str(random.randint(1,19)),"restaurant_id":random.choice(RESTAURANTS),
                   "items":random.sample(ITEMS,random.randint(1,3)),"total":round(random.uniform(80,800),2)}
            count+=1
            print("Order", count, send("/order",order),flush=True)
            if count%3==0: print("Restaurant lookup",send("/restaurants"),flush=True)
            if not args.count or count<args.count:time.sleep(1.5)
    except KeyboardInterrupt:pass

if __name__=="__main__":
    main()
