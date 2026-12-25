import os
from datetime import datetime, timedelta, timezone
import requests
import yfinance as yf
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_CHANNEL_ID = os.environ["SLACK_CHANNEL_ID"]
EVENT_NAME = os.environ.get("EVENT_NAME", "schedule")

STATE_FILE = "last_rate.txt"
STEP_KRW = 10.0  # ±10원 변동 시 알림

# 한글 폰트 설정
font_path = None
for f in font_manager.findSystemFonts():
    if "NanumGothic" in f:
        font_path = f
        break
if font_path:
    font_prop = font_manager.FontProperties(fname=font_path)
    plt.rcParams["font.family"] = font_prop.get_name()
plt.rcParams["axes.unicode_minus"] = False


def load_last_rate():
    if not os.path.exists(STATE_FILE):
        return None
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return float(f.read().strip())
    except Exception:
        return None


def save_last_rate(rate: float):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write(f"{rate:.2f}")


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


def draw_table(ax, title, col_labels, rows, col_widths, highlight_col=None):
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold", pad=8, color="#1E293B")

    table = ax.table(
        cellText=rows,
        colLabels=col_labels,
        colWidths=col_widths,
        cellLoc="center",
        loc="center",
        bbox=[0, 0, 1, 0.92],
    )
    table.auto_set_font_size(False)
    table.set_fontsize(10.5)

    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#CBD5E1")
        cell.set_linewidth(0.8)
        if r == 0:
            cell.set_facecolor("#1E3A8A")
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor("#F8FAFC" if r % 2 == 1 else "#FFFFFF")
            if highlight_col is not None and c == highlight_col:
                val = cell.get_text().get_text()
                if "매수" in val:
                    cell.set_facecolor("#DCFCE7")
                    cell.set_text_props(color="#166534", fontweight="bold")
                elif "주의" in val or "매도" in val:
                    cell.set_facecolor("#FEE2E2")
                    cell.set_text_props(color="#991B1B", fontweight="bold")


def create_report_image(filename, today_str, header_tag, t1_rows, t52_rows, t2_rows, verdict, main_flow, sub_note, verdict_bg, verdict_fg):
    fig = plt.figure(figsize=(8.2, 8.8), dpi=180, facecolor="white")

    fig.text(
        0.5, 0.955,
        f"[ {today_str} {header_tag} ]",
        ha="center", va="center", fontsize=13.5, fontweight="bold", color="#0F172A"
    )

    ax1 = fig.add_axes([0.05, 0.69, 0.90, 0.21])
    draw_table(ax1, "1. 주요 환율 현황", ["항목", "현재가", "전일 대비 등락률"], t1_rows, [0.34, 0.34, 0.32])

    ax2 = fig.add_axes([0.05, 0.50, 0.90, 0.14])
    draw_table(ax2, "2. 52주 범위 (최저 / 중간 / 최고)", ["항목", "52주 최저", "52주 중간", "52주 최고"], t52_rows, [0.25, 0.25, 0.25, 0.25])

    ax3 = fig.add_axes([0.05, 0.22, 0.90, 0.23])
    draw_table(ax3, "3. 4대 핵심 지표 판정", ["지표", "현재 / 계산값", "기준값", "판정"], t2_rows, [0.28, 0.27, 0.25, 0.20], highlight_col=3)

    fig.text(
        0.5, 0.145,
        f"종합 판정 결과 :  {verdict}",
        ha="center", va="center", fontsize=13, fontweight="bold", color=verdict_fg,
        bbox=dict(boxstyle="round,pad=0.65", facecolor=verdict_bg, edgecolor=verdict_fg, linewidth=1.2),
    )

    flow_text = f"오늘의 흐름 (강·약세 진단)\n• 주도 요인 : {main_flow}\n• 교차 검증 : {sub_note}"
    fig.text(
        0.06, 0.055,
        flow_text,
        ha="left", va="center", fontsize=10.5, color="#1E293B", linespacing=1.6,
        bbox=dict(boxstyle="round,pad=0.55", facecolor="#F1F5F9", edgecolor="#CBD5E1", linewidth=0.9),
    )

    plt.savefig(filename, bbox_inches="tight", pad_inches=0.25, facecolor="white")
    plt.close(fig)


def upload_to_slack(image_path: str, title: str, initial_comment: str):
    headers = {"Authorization": f"Bearer {SLACK_BOT_TOKEN}"}
    file_size = os.path.getsize(image_path)

    r1 = requests.get(
        "https://slack.com/api/files.getUploadURLExternal",
        headers=headers,
        params={"filename": os.path.basename(image_path), "length": file_size},
    ).json()
    if not r1.get("ok"):
        raise RuntimeError(f"getUploadURLExternal 실패: {r1}")

    with open(image_path, "rb") as f:
        r2 = requests.post(r1["upload_url"], files={"file": f})
    if r2.status_code != 200:
        raise RuntimeError(f"파일 업로드 실패: {r2.status_code} {r2.text}")

    r3 = requests.post(
        "https://slack.com/api/files.completeUploadExternal",
        headers=headers,
        json={
            "files": [{"id": r1["file_id"], "title": title}],
            "channel_id": SLACK_CHANNEL_ID,
            "initial_comment": initial_comment,
        },
    ).json()
    if not r3.get("ok"):
        raise RuntimeError(f"completeUploadExternal 실패: {r3}")
    print("Slack 이미지 전송 완료!")


def main():
    kst = timezone(timedelta(hours=9))
    now_kst = datetime.now(kst)
    today_str = now_kst.strftime("%y.%m.%d %H:%M")

    # 1. 현재 환율 먼저 확인
    krw_cur, krw_chg, krw_high, krw_low, krw_mid = get_ticker_stats("KRW=X")
    last_rate = load_last_rate()

    # 2. 알림 발송 여부 판단
    is_manual = (EVENT_NAME == "workflow_dispatch")
    is_morning_report = (now_kst.hour == 7 and now_kst.minute < 15)

    diff = None if last_rate is None else (krw_cur - last_rate)
    is_price_alert = (diff is not None and abs(diff) >= STEP_KRW)

    if not (is_manual or is_morning_report or is_price_alert or last_rate is None):
        print(f"변동폭 미달로 스킵합니다. 현재: {krw_cur:,.2f}원 / 기준: {last_rate:,.2f}원 (차이: {diff:+.2f}원)")
        return

    # 알림 사유 문구 설정
    if is_price_alert:
        direction = "▲ 상승 (매도 타이밍 점검)" if diff > 0 else "▼ 하락 (추가 매수 점검)"
        header_tag = f"±10원 변동 알림 ({diff:+.2f}원)"
        comment = f"*🚨 [±10원 환율 변동 알림]* `{last_rate:,.2f}원` → *`{krw_cur:,.2f}원`* (*{diff:+.2f}원*) {direction}"
    elif is_morning_report:
        header_tag = "아침 정기 리포트"
        comment = f"*[{now_kst.strftime('%y.%m.%d')}] 아침 정기 원/달러 리포트* (현재 `{krw_cur:,.2f}원`)"
    else:
        header_tag = "수동 실행 / 초기 기준 설정"
        comment = f"*[{now_kst.strftime('%y.%m.%d')}] 원/달러 리포트* (기준가 `{krw_cur:,.2f}원` 설정 완료)"

    # 3. 나머지 시장 데이터 수집 및 계산
    dxy_cur, dxy_chg, dxy_high, dxy_low, dxy_mid = get_ticker_stats("DX-Y.NYB")
    jpy_cur, jpy_chg, _, _, _ = get_ticker_stats("JPYKRW=X")
    eur_cur, eur_chg, _, _, _ = get_ticker_stats("EURKRW=X")
    jpy_100 = jpy_cur * 100

    avg_gap_ratio = (dxy_mid / krw_mid) * 100
    cur_gap_ratio = (dxy_cur / krw_cur) * 100
    fair_rate = (dxy_cur / avg_gap_ratio) * 100
    krw_percentile = ((krw_cur - krw_low) / (krw_high - krw_low)) * 100

    sig_gap = cur_gap_ratio > avg_gap_ratio
    sig_fair = krw_cur < fair_rate
    sig_krw_mid = krw_cur < krw_mid
    sig_dxy_mid = dxy_cur < dxy_mid
    sig_pct = krw_percentile <= 30.0

    buy_count = sum([sig_gap, sig_fair, sig_krw_mid, sig_dxy_mid, sig_pct])
    if buy_count == 5:
        verdict = "적극 매수 구간 (Strong Buy)"
        verdict_bg, verdict_fg = "#DCFCE7", "#166534"
    elif buy_count >= 3:
        verdict = f"조건부 분할 매수 구간 ({buy_count}개 매수 / {5 - buy_count}개 주의)"
        verdict_bg, verdict_fg = "#FEF9C3", "#854D0E"
    elif buy_count == 2:
        verdict = "관망 및 보유 구간 (Hold)"
        verdict_bg, verdict_fg = "#FFEDD5", "#9A3412"
    else:
        verdict = "분할 매도·고점 경계 구간 (Sell)"
        verdict_bg, verdict_fg = "#FEE2E2", "#991B1B"

    main_flow, sub_note = diagnose_flow(krw_chg, dxy_chg, jpy_chg, eur_chg)

    t1_rows = [
        ["USD/KRW (원/달러)", f"{krw_cur:,.2f}원", f"{krw_chg:+.2f}%"],
        ["DXY (달러 인덱스)", f"{dxy_cur:,.2f}", f"{dxy_chg:+.2f}%"],
        ["JPY(100엔)", f"{jpy_100:,.2f}원", f"{jpy_chg:+.2f}%"],
        ["EUR (원/유로)", f"{eur_cur:,.2f}원", f"{eur_chg:+.2f}%"],
    ]
    t52_rows = [
        ["USD/KRW", f"{krw_low:,.2f}원", f"{krw_mid:,.2f}원", f"{krw_high:,.2f}원"],
        ["DXY", f"{dxy_low:,.2f}", f"{dxy_mid:,.2f}", f"{dxy_high:,.2f}"],
    ]
    t2_rows = [
        ["달러 갭 비율", f"{cur_gap_ratio:.4f}", f"{avg_gap_ratio:.4f}", "매수" if sig_gap else "주의"],
        ["적정 환율", f"{fair_rate:,.2f}원", f"{krw_cur:,.2f}원", "매수" if sig_fair else "주의"],
        ["원/달러 중간값", f"{krw_cur:,.2f}원", f"{krw_mid:,.2f}원", "매수" if sig_krw_mid else "주의"],
        ["DXY 중간값", f"{dxy_cur:,.2f}", f"{dxy_mid:,.2f}", "매수" if sig_dxy_mid else "주의"],
        ["52주 백분위", f"{krw_percentile:.1f}%", "30.0% 이하", "매수" if sig_pct else "주의"],
    ]

    # 4. 이미지 생성 및 업로드
    img_path = "report.png"
    create_report_image(
        img_path, today_str, header_tag, t1_rows, t52_rows, t2_rows,
        verdict, main_flow, sub_note, verdict_bg, verdict_fg
    )
    upload_to_slack(
        img_path,
        title=f"{today_str} USD/KRW 리포트",
        initial_comment=f"{comment}\n• 종합 판정: *{verdict}*",
    )

    # 5. 기준 환율 파일 업데이트
    save_last_rate(krw_cur)


if __name__ == "__main__":
    main()
