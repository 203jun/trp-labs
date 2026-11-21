"""조건검색 WebSocket 흐름/필드 검증 (읽기 전용).

키움 조건검색은 WS 기반:
  LOGIN → CNSRLST(조건식 목록) → CNSRREQ(조건 결과)
매매 TR은 호출하지 않는다.

실행: python -m tools.probe_condition
"""
import asyncio
import json

import websockets

from backend import settings
from backend.kiwoom.client import KiwoomClient


async def main():
    client = KiwoomClient()
    token = client.ensure_token()
    client.close()

    url = settings.KIWOOM_WS_URL
    print(f"WS 연결: {url}")
    async with websockets.connect(url, ping_interval=None) as ws:
        # 1) LOGIN
        await ws.send(json.dumps({"trnm": "LOGIN", "token": token}))

        st = {"idx": 0, "conditions": []}
        async for raw in ws:
            msg = json.loads(raw)
            trnm = msg.get("trnm")

            if trnm == "PING":
                await ws.send(raw)  # 그대로 echo
                continue

            if trnm == "LOGIN":
                print(f"LOGIN return_code={msg.get('return_code')} "
                      f"msg={msg.get('return_msg')}")
                if str(msg.get("return_code")) not in ("0", "None"):
                    break
                # 2) 조건식 목록 요청
                await ws.send(json.dumps({"trnm": "CNSRLST"}))

            elif trnm == "CNSRLST":
                conditions = msg.get("data", [])
                print(f"\n조건식 목록 {len(conditions)}개 (앞 5개): "
                      f"{conditions[:5]}")
                st["conditions"] = conditions
                seq = conditions[0][0]
                await ws.send(json.dumps({
                    "trnm": "CNSRREQ", "seq": str(seq),
                    "search_type": "0", "stex_tp": "K"}))

            elif trnm == "CNSRREQ":
                data = msg.get("data") or []
                name = st["conditions"][st["idx"]][1]
                print(f"  seq={msg.get('seq')} '{name}': {len(data)}종목")
                if data:
                    print(f"\nCNSRREQ 응답 키: {list(msg.keys())}")
                    print("첫 종목 필드:",
                          json.dumps(data[0], ensure_ascii=False))
                    break
                st["idx"] += 1
                if st["idx"] >= min(len(st["conditions"]), 15):
                    print("앞 15개 조건식 모두 결과 없음")
                    break
                seq = st["conditions"][st["idx"]][0]
                await ws.send(json.dumps({
                    "trnm": "CNSRREQ", "seq": str(seq),
                    "search_type": "0", "stex_tp": "K"}))
            else:
                print(f"기타 메시지 trnm={trnm}: "
                      f"{json.dumps(msg, ensure_ascii=False)[:200]}")


if __name__ == "__main__":
    asyncio.run(main())
