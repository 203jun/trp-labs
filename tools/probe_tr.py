"""신규 조회 TR의 엔드포인트/필드명 검증 (읽기 전용, 삼성전자 1회씩).

매매 TR은 절대 호출하지 않는다. 조회성 TR만 테스트.
실행: python -m tools.probe_tr
"""
import json

from backend.kiwoom.client import KiwoomClient

# (라벨, api_id, 시도할 엔드포인트 후보, 요청 바디)
PROBES = [
    ("기본정보 ka10001", "ka10001",
     ["/api/dostk/stkinfo"], {"stk_cd": "005930"}),
    ("투자자기관별 ka10059", "ka10059",
     ["/api/dostk/stkinfo", "/api/dostk/frgnistt"],
     {"dt": "", "stk_cd": "005930", "amt_qty_tp": "1",
      "trde_tp": "0", "unit_tp": "1000"}),
    ("외국인 ka10008", "ka10008",
     ["/api/dostk/stkinfo", "/api/dostk/frgnistt"], {"stk_cd": "005930"}),
]


def main():
    c = KiwoomClient()
    try:
        for label, api_id, paths, body in PROBES:
            print(f"\n===== {label} =====")
            ok = False
            for path in paths:
                try:
                    payload, cont, nkey = c.request(path, api_id, body)
                except Exception as e:
                    print(f"  [{path}] 실패: {e}")
                    continue
                ok = True
                print(f"  [{path}] 성공. 최상위 키: {list(payload.keys())[:15]}")
                for k, v in payload.items():
                    if isinstance(v, list) and v and isinstance(v[0], dict):
                        print(f"  리스트 '{k}' 첫 항목: "
                              f"{json.dumps(v[0], ensure_ascii=False)[:400]}")
                    elif not isinstance(v, (list, dict)) and k not in (
                            "return_code", "return_msg"):
                        pass
                # 스칼라 필드(기본정보류)는 통째로 일부 출력
                scalars = {k: v for k, v in payload.items()
                           if not isinstance(v, (list, dict))
                           and k not in ("return_code", "return_msg")}
                if scalars:
                    print("  스칼라 필드:",
                          json.dumps(scalars, ensure_ascii=False)[:600])
                break
            if not ok:
                print("  모든 엔드포인트 실패")
    finally:
        c.close()


if __name__ == "__main__":
    main()
