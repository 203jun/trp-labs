"""KRX·NXT·통합 가격 점검 — 읽기 전용, 저장 안 함 (2026-12-29).

관심종목 목록(ka10095)과 종목상세(실시간 체결 0B)의 가격이 다르게 나와서,
같은 종목을 코드 셋으로 받아 비교한다: 005930(KRX) · 005930_NX(NXT) · 005930_AL(통합).
  1) ka10095 다종목 시세   — 날짜(dt)·현재가
  2) ka10001 기본정보      — 현재가
  3) 실시간 체결(0B) N초    — 코드마다 받은 체결 수·마지막 가격·응답에 온 item 이름
매매·주문 TR 은 부르지 않는다. 서버: /opt/trp-labs/deploy/cli.sh probe-nxt [005930] [--secs 15]
참고: 웹서버도 키움 WS 를 쓰고 있어, 이 점검이 붙는 동안 웹서버 실시간이 잠깐 끊겼다 다시 붙을 수 있다.
"""
import asyncio
import json
import sys


def _suffixes(code):
    return [(code, "KRX"), (code + "_NX", "NXT"), (code + "_AL", "통합")]


def probe_rest(code):
    from backend import settings
    from backend.kiwoom import tr
    from backend.kiwoom.client import KiwoomClient
    print(f"서버: {'모의투자' if settings.USE_MOCK else '실서버'}")
    c = KiwoomClient()
    try:
        print("\n===== 1) ka10095 다종목 시세 =====")
        for cd, name in _suffixes(code):
            try:
                p, _, _ = c.request(tr.PATH_STKINFO, tr.TR_MULTI_QUOTE, {"stk_cd": cd})
                rows = p.get(tr.MULTI_QUOTE_KEY) or []
                if not rows:
                    print(f"  {name:4} {cd:10} 줄 없음 — return_code={p.get('return_code')} {p.get('return_msg')}")
                for r in rows:
                    print(f"  {name:4} {cd:10} stk_cd={r.get('stk_cd')} dt={r.get('dt')} 현재가={r.get('cur_prc')} "
                          f"시가={r.get('open_pric')} 거래량={r.get('trde_qty')}")
            except Exception as e:
                print(f"  {name:4} {cd:10} 오류: {str(e)[:200]}")
        print("\n===== 2) ka10001 기본정보 =====")
        for cd, name in _suffixes(code):
            try:
                p, _, _ = c.request(tr.PATH_STKINFO, tr.TR_STOCK_INFO, {"stk_cd": cd})
                print(f"  {name:4} {cd:10} stk_cd={p.get('stk_cd')} 현재가={p.get('cur_prc')} 등락률={p.get('flu_rt')} "
                      f"거래량={p.get('trde_qty')} return_code={p.get('return_code')} {p.get('return_msg') or ''}")
            except Exception as e:
                print(f"  {name:4} {cd:10} 오류: {str(e)[:200]}")
        return c.ensure_token()
    finally:
        c.close()


async def probe_ws(code, token, secs):
    import websockets
    from backend import settings
    from backend.kiwoom import tr
    print(f"\n===== 3) 실시간 체결(0B) {secs}초 =====")
    codes = [cd for cd, _ in _suffixes(code)]
    got = {}
    async with websockets.connect(settings.KIWOOM_WS_URL, ping_interval=None, open_timeout=10) as ws:
        await ws.send(json.dumps({"trnm": "LOGIN", "token": token}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            if msg.get("trnm") == "PING":
                await ws.send(json.dumps(msg))
                continue
            if msg.get("trnm") == "LOGIN":
                print(f"  LOGIN return_code={msg.get('return_code')} {msg.get('return_msg') or ''}")
                if str(msg.get("return_code")) not in ("0", "None"):
                    return
                break
        await ws.send(json.dumps({"trnm": "REG", "grp_no": "9", "refresh": "1",
                                  "data": [{"item": codes, "type": [tr.REALTIME_TYPE_TRADE]}]}))
        loop = asyncio.get_running_loop()
        end = loop.time() + secs
        while loop.time() < end:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - loop.time()))
            except asyncio.TimeoutError:
                break
            msg = json.loads(raw)
            t = msg.get("trnm")
            if t == "PING":
                await ws.send(raw)
            elif t == "REG":
                print(f"  REG 응답 return_code={msg.get('return_code')} {msg.get('return_msg') or ''}")
            elif t == "REAL":
                for it in msg.get("data") or []:
                    v = it.get("values") or {}
                    k = str(it.get("item"))
                    g = got.setdefault(k, {"n": 0})
                    g["n"] += 1
                    g["price"] = v.get(tr.RT_FIDS["price"])
                    g["time"] = v.get(tr.RT_FIDS["time"])
        with_rm = {"trnm": "REMOVE", "grp_no": "9", "data": [{"item": codes, "type": [tr.REALTIME_TYPE_TRADE]}]}
        await ws.send(json.dumps(with_rm))
    if not got:
        print("  받은 체결 없음 (장 시간 밖이거나 이 코드들로는 안 옴)")
    for k, g in got.items():
        print(f"  item={k:12} 체결 {g['n']}번 · 마지막 {g.get('time')} 가격 {g.get('price')}")


def main(argv=None):
    argv = list(sys.argv[2:] if argv is None else argv)
    secs = 15
    if "--secs" in argv:
        i = argv.index("--secs")
        secs = int(argv[i + 1])
        del argv[i:i + 2]
    code = argv[0] if argv else "005930"
    token = probe_rest(code)
    try:
        asyncio.run(probe_ws(code, token, secs))
    except Exception as e:
        print(f"  WS 오류: {str(e)[:200]}")
    print("\n끝 — 이 결과를 그대로 보내 주세요.")


if __name__ == "__main__":
    main(sys.argv[1:])
