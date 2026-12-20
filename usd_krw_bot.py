import os
import json
import urllib.request
import unicodedata
from datetime import datetime, timedelta, timezone
import yfinance as yf

SLACK_WEBHOOK_URL = os.environ["SLACK_WEBHOOK_URL"]

def disp_width(text: str) -> int:
    """한글(2칸), 영문/숫자(1칸) 실제 표시 너비 계산"""
    w = 0
    for ch in text:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w

def pad(text: str, width: int, align: str = "left") -> str:
    """표 칸 너비에 맞춰 공백 정렬"""
    gap = max(0, width - disp_width(text))
    if align == "right":
        return (" " * gap) + text
    return text + (" " * gap)

def get_ticker_stats(symbol: str):
    ticker = yf.Ticker(symbol)
    hist = ticker.history(period="1y")
    if hist.empty or len(hist) < 2:
        raise ValueError(f"{symbol} 데이터를 불러오지 못했습니다.")

    current = float(hist["Close"].iloc[-1])
    prev = float(hist["Close"].iloc[-2])
    pct_change = ((current - prev) / prev) * 100.0

    high_52w = float(hist["High"].max())
    low_52w = float(hist["Low"].min())
    mid_52w = (high_52w + low_52w) / 2.0
    return current, pct_change, high_52w, low_52w, mid_52w

def diagnose_flow(krw_chg: float, dxy_chg: float, jpy_chg: float, eur_chg: float):
    if krw_chg > 0 and dxy_chg > 0:
        main_flow = "달러 강세 주도 (글로벌 달러 상승)"
    elif krw_chg > 0 and dxy_chg <= 0:
        main_flow = "원화 독자 약세 (국내 요인·수급 영향)"
    elif krw_chg < 0 and dxy_chg < 0:
        main_flow = "달러 약세 주도 (글로벌 달러 하락)"
    elif krw_chg < 0 and dxy_chg >= 0:
        main_flow = "원화 독자 강세 (국내 호재·외국인 수급 등)"
    else:
        main_flow = "보합세 (뚜렷한 방향성 없음)"

    if krw_chg > 0 and jpy_chg > 0 and eur_chg > 0:
        sub_note = "원/엔·원/유로 모두 상승 → 전반적 원화 약세 확실"
    elif krw_chg < 0 and jpy_chg < 0 and eur_chg < 0:
        sub_note = "원/엔·원/유로 모두 하락 → 전반적 원화 강세 확실"
    elif krw_chg > 0 and jpy_chg <= 0 and eur_chg <= 0:
        sub_note = "원/엔·원/유로 보합/하락 → 달러만의 독자 강세"
    elif krw_chg < 0 and jpy_chg >= 0 and eur_chg >= 0:
        sub_note = "원/엔·원/유로 보합/상승 → 달러만의 독자 약세"
    else:
        sub_note = "엔·유로 방향 엇갈림 → 통화별 개별 요인 혼재"

    return main_flow, sub_note

def main():
    # 한국시간(KST) 기준 날짜 (YY.MM.DD)
    kst = timezone(timedelta(hours=9))
    today_str = datetime.now(kst).strftime("%y.%m.%d")

    # 1. 시장 데이터 수집
    krw_cur, krw_chg, krw_high, krw_low, krw_mid = get_ticker_stats("KRW=X")
    dxy_cur, dxy_chg, dxy_high, dxy_low, dxy_mid = get_ticker_stats("DX-Y.NYB")
    jpy_cur, jpy_chg, _, _, _ = get_ticker_stats("JPYKRW=X")
    eur_cur, eur_chg, _, _, _ = get_ticker_stats("EURKRW=X")
    jpy_100 = jpy_cur * 100

    # 2. 지표 계산
    avg_gap_ratio = (dxy_mid / krw_mid) * 100
    cur_gap_ratio = (dxy_cur / krw_cur) * 100
    fair_rate = (dxy_cur / avg_gap_ratio) * 100
    krw_percentile = ((krw_cur - krw_low) / (krw_high - krw_low)) * 100

    # 3. 판정 로직
    sig_gap = cur_gap_ratio > avg_gap_ratio
    sig_fair = krw_cur < fair_rate
    sig_krw_mid = krw_cur < krw_mid
    sig_dxy_mid = dxy_cur < dxy_mid
    sig_pct = krw_percentile <= 30.0

    buy_count = sum([sig_gap, sig_fair, sig_krw_mid, sig_dxy_mid, sig_pct])
    if buy_count == 5:
        verdict = "🟢 적극 매수 구간 (Strong Buy)"
    elif buy_count >= 3:
        verdict = f"🟡 조건부 분할 매수 구간 ({buy_count}개 매수 / {5 - buy_count}개 주의)"
    elif buy_count == 2:
        verdict = "🟠 관망 및 보유 구간 (Hold)"
    else:
        verdict = "🔴 분할 매도·고점 경계 구간 (Sell)"

    main_flow, sub_note = diagnose_flow(krw_chg, dxy_chg, jpy_chg, eur_chg)

    # 4. 요청하신 순서와 양식 그대로 표 생성
    t_header = [
        f"[ {today_str} 기준 원/달러(USD/KRW) 매수·매도 판정 리포트 ]"
    ]

    t1_rows = [
        ("USD/KRW",  f"{krw_cur:,.2f}원", f"{krw_chg:+.2f}%"),
        ("DXY",      f"{dxy_cur:,.2f}",   f"{dxy_chg:+.2f}%"),
        ("JPY(100)", f"{jpy_100:,.2f}원", f"{jpy_chg:+.2f}%"),
        ("EUR",      f"{eur_cur:,.2f}원", f"{eur_chg:+.2f}%"),
    ]
    t1 = [
        "",
        "[ 주요 환율 현황 ]",
        f"{pad('항목', 10)} {pad('현재가', 11, 'right')} {pad('등락률', 8, 'right')}",
        "-" * 31
    ]
    for name, val, chg in t1_rows:
        t1.append(f"{pad(name, 10)} {pad(val, 11, 'right')} {pad(chg, 8, 'right')}")

    t_52w_rows = [
        ("USD/KRW", f"{krw_low:,.2f}", f"{krw_mid:,.2f}", f"{krw_high:,.2f}"),
        ("DXY",     f"{dxy_low:,.2f}", f"{dxy_mid:,.2f}", f"{dxy_high:,.2f}"),
    ]
    t_52w = [
        "",
        "[ 52주 범위 (최저 / 중간 / 최고) ]",
        f"{pad('항목', 9)} {pad('최저', 10, 'right')} {pad('중간', 10, 'right')} {pad('최고', 10, 'right')}",
        "-" * 42
    ]
    for name, low_v, mid_v, high_v in t_52w_rows:
        t_52w.append(f"{pad(name, 9)} {pad(low_v, 10, 'right')} {pad(mid_v, 10, 'right')} {pad(high_v, 10, 'right')}")

    t2_rows = [
        ("갭 비율",   f"{cur_gap_ratio:.4f}", f"{avg_gap_ratio:.4f}", "매수" if sig_gap else "주의"),
        ("적정 환율", f"{fair_rate:,.2f}",    f"{krw_cur:,.2f}",      "매수" if sig_fair else "주의"),
        ("KRW중간",   f"{krw_cur:,.2f}",      f"{krw_mid:,.2f}",      "매수" if sig_krw_mid else "주의"),
        ("DXY중간",   f"{dxy_cur:,.2f}",      f"{dxy_mid:,.2f}",      "매수" if sig_dxy_mid else "주의"),
        ("52주위치",  f"{krw_percentile:.1f}%", "30.0%",              "매수" if sig_pct else "주의"),
    ]
    t2 = [
        "",
        "[ 4대 지표 판정 ]",
        f"{pad('지표', 10)} {pad('현재/계산', 9, 'right')} {pad('기준값', 9, 'right')} {pad('판정', 4, 'right')}",
        "-" * 35
    ]
    for name, cur_v, ref_v, res in t2_rows:
        t2.append(f"{pad(name, 10)} {pad(cur_v, 9, 'right')} {pad(ref_v, 9, 'right')} {pad(res, 4, 'right')}")

    t_verdict = [
        "",
        "[ 종합 판정 결과 ]",
        f"{verdict}",
    ]

    t_flow = [
        "",
        "[ 오늘의 흐름 (강·약세 진단) ]",
        f"- 주도 요인 : {main_flow}",
        f"- 교차 검증 : {sub_note}",
    ]

    table_str = "\n".join(t_header + t1 + t_52w + t2 + t_verdict + t_flow)

    # 5. Slack 전송
    payload_dict = {
        "text": f"[{today_str}] 원/달러 리포트: {verdict} ({krw_cur:,.2f}원)",
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"```{table_str}```"}
            }
        ]
    }

    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        SLACK_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        print("Slack 전송 완료:", resp.status)

if __name__ == "__main__":
    main()
