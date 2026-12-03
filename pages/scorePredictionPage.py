import sys
from pathlib import Path

# プロジェクトルートを Python パスに追加
project_root = Path(__file__).resolve().parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

import io
import os
import pandas as pd
import streamlit as st
from data.racer_course_repository import (
    get_racer_basic_info,
    get_racer_course_st_avg,
    get_racer_course_stat,
)
from data.venue_repository import get_all_venues
from logic.betting.betting_decision import generate_final_betting_recommendation
from logic.main_logic import calculate_full_race_scores
#結果スナップショット用追加
from datetime import date
import streamlit as st
from logic.snapshot_exporter import (
    build_prediction_snapshot,
    save_snapshot_to_daily_folder,
)
from logic.exhibition_exporter import (
    build_exhibition_payload,
    exhibition_file_to_json_bytes,
    extract_exhibition_and_course_rows,
    save_exhibition_json_to_folder,
)

# --- タイトル ＆ 管理画面への戻るボタン ---
st.title("🚤 ボートレース総合スコア予測")

col_head1, col_head2 = st.columns([7, 3])
with col_head1:
    st.caption("Webサイトからデータを貼り付けて表に反映し、スコアと順位・買い目を算出します。")
with col_head2:
    if st.button("⬅️ 番組データ管理画面へ戻る", type="secondary", use_container_width=True):
        st.switch_page("pages/programDataManagementPage.py")
st.markdown("---")

# ------------------------------------------------------------------------------
# 1. 画面上部設定: 競艇場 & 気象条件
# ------------------------------------------------------------------------------
st.subheader("⚙️ レース基本設定 & 気象条件")

col_top1, col_top2, col_top3, col_top4 = st.columns(4)

with col_top1:
    st.markdown("##### 📍 競艇場選択")
    venue_list = get_all_venues()

    preset_venue = st.session_state.get("preset_venue_name")
    if preset_venue and preset_venue in venue_list:
        default_index = venue_list.index(preset_venue)
    else:
        default_index = venue_list.index("大村") if "大村" in venue_list else 0

    selected_venue = st.selectbox(
        "競艇場",
        venue_list,
        index=default_index,
        filter_mode=None,
    )

with col_top2:
    st.markdown("##### 🌬️ 風条件")
    wind_direction = st.selectbox("風向", ["無風", "追い風", "向かい風"], index=0)

    wind_strength = st.selectbox(
        "風力",
        ["無風", "弱風", "強風"],
        index=0,
        key="wind_strength_select",
    )

    if wind_strength == "無風":
        wind_speed = 0.0
    elif wind_strength == "強風":
        wind_speed = 5.0
    else:
        wind_speed = 2.0

with col_top3:
    st.markdown("##### 🌊 潮条件")
    tide_state = st.selectbox(
        "潮の状態", ["なし", "満潮", "干潮", "中潮", "小潮"], index=0
    )

with col_top4:
    st.markdown("##### ⚙️ 水面コンディション")
    is_stabilizer = st.checkbox("安定板装着（当地勝率1.2倍）", value=False, key="score_is_stabilizer")

weather_info = {
    "wind_direction": wind_direction,
    "wind_speed": wind_speed,
    "tide_state": tide_state,
    "is_stabilizer": is_stabilizer,
}

# 番組表ページからの引き継ぎ（一度だけ取得してウィジェットの session_state に反映）
preset_date_str = st.session_state.pop("preset_event_date", None)
if preset_date_str:
    try:
        st.session_state["snapshot_race_date"] = date.fromisoformat(preset_date_str)
    except ValueError:
        pass

preset_race_no = st.session_state.pop("preset_race_number", None)
if preset_race_no in list(range(1, 13)):
    st.session_state["snapshot_race_no"] = int(preset_race_no)

# 画面上部のレース設定エリア（既存の設定と並べて配置）
col_date, col_race = st.columns([1, 1])
with col_date:
    selected_date = st.date_input(
        "開催日",
        value=st.session_state.get("snapshot_race_date", date.today()),
        key="snapshot_race_date",
    )
with col_race:
    selected_race_no = st.selectbox(
        "レース番号",
        options=list(range(1, 13)),
        index=list(range(1, 13)).index(st.session_state.get("snapshot_race_no", 1)),
        format_func=lambda r: f"{r}R",
        key="snapshot_race_no",
    )


st.markdown("---")

# ------------------------------------------------------------------------------
# 2. 縦12項目 × 6艇 のデータ一括コピペ & 表編集エリア
# ------------------------------------------------------------------------------
index_items = [
    "登録番号",  # 0行目
    "名前",      # 1行目
    "ランク",    # 2行目
    "2連対率",  # 3行目
    "今期",      # 4行目
    "全国",      # 5行目
    "当地",      # 6行目
    "展示",      # 7行目
    "周回",      # 8行目
    "周り足",    # 9行目
    "直線",      # 10行目
    "ST",        # 11行目
]
columns = [f"{i+1}号艇" for i in range(6)]

if "grid_df" not in st.session_state:
    st.session_state.grid_df = pd.DataFrame(
        "", index=index_items, columns=columns, dtype=object
    )

if "input_text" not in st.session_state:
    st.session_state.input_text = ""


def clear_text():
    st.session_state.input_text = ""


def reset_grid():
    st.session_state.grid_df = pd.DataFrame(
        "", index=index_items, columns=columns, dtype=object
    )


st.subheader("📋 1. Webサイトからのデータ貼り付け")

raw_text = st.text_area(
    label="コピペ用エリア",
    key="input_text",
    height=120,
    placeholder="例:\nST\t.18\t.01\t.15\t.22\t.16\t.18",
    label_visibility="collapsed",
)

col_btn1, col_btn2, col_btn3, _ = st.columns([2, 2, 2, 4])

with col_btn1:
    if st.button("📥 表に反映する", type="primary", use_container_width=True):
        if raw_text.strip():
            try:
                import re

                lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]

                for r, line in enumerate(lines):
                    row_values = [v.strip() for v in re.split(r"\s+", line) if v.strip()]

                    if not row_values:
                        continue

                    first_val = row_values[0]

                    if first_val in index_items:
                        target_row_idx = index_items.index(first_val)
                        clean_values = row_values[1:]
                    else:
                        if r == 0:
                            target_row_idx = index_items.index("登録番号")
                        else:
                            target_row_idx = min(r, len(index_items) - 1)
                        clean_values = row_values

                    if target_row_idx < len(index_items):
                        cols_to_copy = min(len(clean_values), 6)
                        for c in range(cols_to_copy):
                            val_str = str(clean_values[c]).strip()

                            clean_val = (
                                val_str.replace("%", "")
                                .replace("％", "")
                            )

                            # --- 【修正箇所①】 ST行のフライング(F)判定処理 ---
                            if index_items[target_row_idx] == "ST":
                                if clean_val.startswith(("F.", "f.")):
                                    clean_val = "-" + clean_val[2:]
                                elif clean_val.startswith(("F", "f")) and len(clean_val) > 1:
                                    clean_val = "-" + clean_val[1:]
                                elif clean_val.startswith(("L.", "l.")):
                                    clean_val = "0.0"  # 出遅れ(L)は欠損/0扱い
                            else:
                                clean_val = clean_val.replace("F.", "0.").replace("f.", "0.").replace("L.", "0.")

                            if clean_val.startswith("."):
                                clean_val = "0" + clean_val
                            elif clean_val.startswith("-."):
                                clean_val = "-0" + clean_val[2:]

                            st.session_state.grid_df.iloc[target_row_idx, c] = clean_val

                # 選手基本情報の補完
                toban_row_idx = index_items.index("登録番号")
                name_row_idx = index_items.index("名前")
                rank_row_idx = index_items.index("ランク")
                st_row_idx = index_items.index("今期")

                for c in range(6):
                    toban_val = str(st.session_state.grid_df.iloc[toban_row_idx, c]).strip()
                    if toban_val:
                        info = get_racer_basic_info(toban_val)
                        if info["name"]:
                            st.session_state.grid_df.iloc[name_row_idx, c] = info["name"]
                        if info["rank"]:
                            st.session_state.grid_df.iloc[rank_row_idx, c] = info["rank"]

                        # 貼り付け直後は枠番（1〜6コース）に合わせたコース別平均STを優先し、なければ全体平均STを使用
                        course_st = get_racer_course_st_avg(toban_val, c + 1)
                        if course_st:
                            st.session_state.grid_df.iloc[st_row_idx, c] = course_st
                        elif info["st_avg"]:
                            st.session_state.grid_df.iloc[st_row_idx, c] = info["st_avg"]

                st.success("データを反映し、登番から選手情報（名前・ランク・今期ST）を補完しました！")
                st.rerun()
            except Exception as e:
                st.error(f"データの解析に失敗しました: {e}")
        else:
            st.warning("テキストエリアにデータが入力されていません。")

with col_btn2:
    st.button("🧹 エリアをクリア", use_container_width=True, on_click=clear_text)

with col_btn3:
    st.button("🗑️ 表をリセット", use_container_width=True, on_click=reset_grid)

st.subheader("2. データ確認・微調整")

edited_df = st.data_editor(
    st.session_state.grid_df,
    num_rows="fixed",
    use_container_width=True,
    key="boat_editor",
)
st.session_state.grid_df = edited_df

# ------------------------------------------------------------------------------
# 4. 進入コース設定
# ------------------------------------------------------------------------------
st.markdown("---")
st.markdown("#### 🧭 進入コース設定")
st.caption("前付け等のコース変動がある場合は各艇の進入コースを変更してください（初期値は枠番通り）。")

st_row_idx = index_items.index("今期")
toban_row_idx = index_items.index("登録番号")
st_updated = False

course_cols = st.columns(6)
updated_courses = []

for i, col in enumerate(course_cols):
    pit_no = i + 1
    with col:
        chosen_course = st.selectbox(
            f"{pit_no}号艇 コース",
            options=[1, 2, 3, 4, 5, 6],
            index=pit_no - 1,
            key=f"entry_course_pit_{pit_no}",
        )
        updated_courses.append(chosen_course)

        prev_course_key = f"_applied_course_pit_{pit_no}"
        if st.session_state.get(prev_course_key) != chosen_course:
            st.session_state[prev_course_key] = chosen_course
            toban_val = str(st.session_state.grid_df.iloc[toban_row_idx, i]).strip()
            if toban_val:
                course_st = get_racer_course_st_avg(toban_val, chosen_course)
                if course_st:
                    st.session_state.grid_df.iloc[st_row_idx, i] = course_st
                    st_updated = True

if st_updated:
    st.rerun()

# ------------------------------------------------------------------------------
# 3. 入力データからの抽出＆データ整形
# ------------------------------------------------------------------------------
def safe_float(val, default=0.0):
    try:
        return float(val) if str(val).strip() != "" else default
    except (ValueError, TypeError):
        return default

racers_data = []
exhibition_data = []

for pit_no in range(1, 7):
    col_name = f"{pit_no}号艇"
    col_data = edited_df[col_name]

    r_id = str(col_data.get("登録番号", "")).strip() or f"400{pit_no}"
    r_name = str(col_data.get("名前", "")).strip() or f"選手{pit_no}"
    r_rank = str(col_data.get("ランク", "")).strip() or "B2"

    chosen_course = updated_courses[pit_no - 1]
    
    ex_col_name = f"{chosen_course}号艇"
    ex_col_data = edited_df[ex_col_name]
    # --- 【修正箇所②】 展示STのフライング判定とフラグ保持 ---
    raw_ex_st = safe_float(ex_col_data.get("ST"), 0.15)
    is_f_flag = raw_ex_st < 0.0  # マイナス値の場合はフライングフラグをTrueに設定


    racers_data.append(
        {
            "pit_no": pit_no,
            "entry_course": chosen_course,
            "racer_id": r_id,
            "racer_name": r_name,
            "rank": r_rank,
            "motor_rate": safe_float(col_data.get("2連対率"), 30.0),
            "avg_st": safe_float(col_data.get("今期"), 0.15),
            "national_win_rate": safe_float(col_data.get("全国"), 5.0),
            "local_win_rate": safe_float(col_data.get("当地"), 5.0),
        }
    )

    exhibition_data.append(
        {
            "pit_no": pit_no,
            "entry_course": chosen_course,
            "exhibition_time": safe_float(ex_col_data.get("展示"), 6.70),
            "lap_time": safe_float(ex_col_data.get("周回"), 37.0),
            "turn_foot": safe_float(ex_col_data.get("周り足"), 1.5),
            "straight_line": safe_float(ex_col_data.get("直線"), 1.5),
            "exhibition_st": raw_ex_st,  # マイナス値を保持したまま引き渡す
            "is_flying": is_f_flag,      # 明示的にフライングフラグを連携
        }
    )

# ------------------------------------------------------------------------------
# 5. 予測実行 & 結果表示
# ------------------------------------------------------------------------------
st.markdown("---")
if st.button("🚀 レーススコア予測を実行", type="primary", use_container_width=True):
    try:
        results = calculate_full_race_scores(
            venue_name=selected_venue,
            race_racers_data=racers_data,
            race_exhibition_data=exhibition_data,
            weather_info=weather_info,
        )

        st.success(f"【{selected_venue}】予測集計が完了しました！")

        st.subheader("🎫 展開予想 ＆ 3連単推奨買い目")

        bet_recommendation = generate_final_betting_recommendation(
            racer_scores=results,
            race_racers_data=racers_data,
            race_exhibition_data=exhibition_data,
        )

        col_dev1, col_dev2, col_dev3 = st.columns(3)
        with col_dev1:
            st.metric(label="主展開予想", value=bet_recommendation["primary_development"])
        with col_dev2:
            st.metric(label="展開ランク", value=f"{bet_recommendation['development_rank']} ランク")
        with col_dev3:
            st.metric(label="総合信頼度", value=bet_recommendation["confidence"])

        st.info(f"💡 **買い目方針:** {bet_recommendation['betting_policy']}")

        col_bet1, col_bet2 = st.columns([1, 1])

        with col_bet1:
            st.markdown("##### 🎯 推奨買い目一覧")
            bets_list = bet_recommendation.get("recommended_bets", [])
            if bets_list:
                df_bets = pd.DataFrame(bets_list)
                df_bets.columns = ["買い目 (3連単)", "推奨配分 (比率 %)"]
                st.dataframe(df_bets, use_container_width=True, hide_index=True)
            else:
                st.write("買い目データなし")

        with col_bet2:
            with st.expander("🔍 展開ロジックの評価詳細を表示"):
                st.json(bet_recommendation.get("development_details", {}))

        st.markdown("---")

        st.subheader("📊 総合評価一覧")
        table_rows = []
        for r in results:
            sb = r["score_breakdown"]
            rb = sb["racer_breakdown"]
            table_rows.append(
                {
                    "予測順位": f"{r['predicted_rank']}位",
                    "艇番": f"{r['pit_no']}号艇",
                    "進入": f"{r['entry_course']}コース",
                    "総合スコア": r["total_score"],
                    "選手基本": sb["racer_base_subtotal"],
                    "階級": rb.get("rank_score", 0),
                    "勝率": rb.get("win_rate_score", 0),
                    "モーター": rb.get("motor_score", 0),
                    "平均ST": rb.get("avg_st_score", 0),
                    "コース": rb.get("course_score", 0),
                    "展示": sb["exhibition_score"],
                    "展示ST": sb["exhibition_st_score"],
                    "風": sb["wind_score"],
                    "潮": sb["tide_score"],
                }
            )

        df_results = pd.DataFrame(table_rows)
        st.dataframe(df_results, use_container_width=True, hide_index=True)

        st.subheader("⚙️ モーター・展示足比較（上位3位ハイライト）")

        detail_rows = []
        for r, ex in zip(racers_data, exhibition_data):
            detail_rows.append(
                {
                    "艇番号": f"{r['pit_no']}号艇",
                    "モータ2連対率": float(r["motor_rate"]),
                    "展示タイム": float(ex["exhibition_time"]),
                    "周回タイム": float(ex["lap_time"]),
                    "回り足": float(ex["turn_foot"]),
                    "直線": float(ex["straight_line"]),
                }
            )

        df_detail = pd.DataFrame(detail_rows)

        def highlight_top3(df: pd.DataFrame) -> pd.DataFrame:
            styles = pd.DataFrame("", index=df.index, columns=df.columns)

            color_1st = "background-color: #ffcdd2; color: #b71c1c; font-weight: bold;"
            color_2nd = "background-color: #fff9c4; color: #826a00; font-weight: bold;"
            color_3rd = "background-color: #c8e6c9; color: #1b5e20; font-weight: bold;"

            ascending_rules = {
                "モータ2連対率": False,
                "展示タイム": True,
                "周回タイム": True,
                "回り足": True,
                "直線": True,
            }

            for col, is_asc in ascending_rules.items():
                if col in df.columns:
                    unique_vals = sorted(df[col].dropna().unique(), reverse=not is_asc)
                    for idx, val in df[col].items():
                        if len(unique_vals) > 0 and val == unique_vals[0]:
                            styles.loc[idx, col] = color_1st
                        elif len(unique_vals) > 1 and val == unique_vals[1]:
                            styles.loc[idx, col] = color_2nd
                        elif len(unique_vals) > 2 and val == unique_vals[2]:
                            styles.loc[idx, col] = color_3rd

            return styles

        styled_df = (
            df_detail.style
            .format({
                "モータ2連対率": "{:.1f}",
                "展示タイム": "{:.2f}",
                "周回タイム": "{:.2f}",
                "回り足": "{:.2f}",
                "直線": "{:.2f}",
            })
            .apply(highlight_top3, axis=None)
        )

        st.dataframe(styled_df, use_container_width=True, hide_index=True)

        st.subheader("🎯 進入コース別実績（勝率一覧）")

        course_stats_rows = []
        for r in racers_data:
            stats = get_racer_course_stat(
                racer_id=r["racer_id"],
                course_no=r["entry_course"]
            )
            course_stats_rows.append(
                {
                    "艇番": f"{r['pit_no']}号艇",
                    "1着率": float(stats.get("win_1st_rate", 0.0)),
                    "2着率": float(stats.get("win_2nd_rate", 0.0)),
                    "3着率": float(stats.get("win_3rd_rate", 0.0)),
                    "3連対率": float(stats.get("win_3in_rate", 0.0)),
                }
            )

        df_course_stats = pd.DataFrame(course_stats_rows)

        def highlight_green_gradient(df: pd.DataFrame) -> pd.DataFrame:
            styles = pd.DataFrame("", index=df.index, columns=df.columns)

            green_colors = [
                "background-color: #2e7d32; color: #ffffff; font-weight: bold;",
                "background-color: #4caf50; color: #ffffff; font-weight: bold;",
                "background-color: #81c784; color: #000000; font-weight: bold;",
                "background-color: #a5d6a7; color: #000000;",
                "background-color: #c8e6c9; color: #000000;",
                "background-color: #e8f5e9; color: #000000;",
            ]

            target_cols = ["1着率", "2着率", "3着率", "3連対率"]
            for col in target_cols:
                if col in df.columns:
                    unique_vals = sorted(df[col].dropna().unique(), reverse=True)
                    for idx, val in df[col].items():
                        if val in unique_vals:
                            rank_idx = unique_vals.index(val)
                            if rank_idx < len(green_colors):
                                styles.loc[idx, col] = green_colors[rank_idx]

            return styles

        styled_course_df = (
            df_course_stats.style
            .format({
                "1着率": "{:.1f}%",
                "2着率": "{:.1f}%",
                "3着率": "{:.1f}%",
                "3連対率": "{:.1f}%",
            })
            .apply(highlight_green_gradient, axis=None)
        )

        st.dataframe(styled_course_df, use_container_width=True, hide_index=True)

        # --- 予想スナップショットの生成・セッション保存 ---
        predictions_payload = []
        for r in results:
            pit = r["pit_no"]
            racer_item = next((item for item in racers_data if item["pit_no"] == pit), {})
            ex_item = next((item for item in exhibition_data if item["pit_no"] == pit), {})
            predictions_payload.append(
                {
                    "predicted_rank": r["predicted_rank"],
                    "pit_no": pit,
                    "entry_course": r["entry_course"],
                    "racer_id": racer_item.get("racer_id", ""),
                    "racer_name": racer_item.get("racer_name", ""),
                    "rank": racer_item.get("rank", ""),
                    "total_score": r["total_score"],
                    "score_breakdown": r.get("score_breakdown", {}),
                    "exhibition_time": ex_item.get("exhibition_time"),
                    "exhibition_st": ex_item.get("exhibition_st"),
                    "is_flying": ex_item.get("is_flying", False),
                }
            )

        betting_payload = {
            "primary_development": bet_recommendation.get("primary_development"),
            "development_rank": bet_recommendation.get("development_rank"),
            "confidence": bet_recommendation.get("confidence"),
            "betting_policy": bet_recommendation.get("betting_policy"),
            "recommended_bets": bet_recommendation.get("recommended_bets", []),
        }

        snapshot = build_prediction_snapshot(
            venue_name=selected_venue,
            race_no=selected_race_no,
            logic_type="standard",
            weather_info=weather_info,
            predictions=predictions_payload,
            betting_info=betting_payload,
            race_date=selected_date.strftime("%Y-%m-%d"),
        )
        
        app_root = Path(__file__).resolve().parents[1]
        saved_path = save_snapshot_to_daily_folder(
            snapshot=snapshot,
            output_dir=app_root / "exported_snapshots",
        )
        
        st.session_state["std_last_saved_snapshot_path"] = str(saved_path)
        st.session_state["std_last_saved_race_label"] = (
            f"{snapshot['race_info']['date']} / {snapshot['race_info']['venue_name']} "
            f"{snapshot['race_info']['race_no']}R（standard）"
        )

        # --- 予想実行ボタン押下時の処理内 ---
        # 「🧭 進入コース設定」で選択された各艇（1〜6号艇）の進入コースを取得
        # ※ 通常画面: entry_course_pit_{pit} / 江戸川画面: edo_course_{pit}
        courses_by_pit = {
            pit: st.session_state.get(f"entry_course_pit_{pit}", pit)
            for pit in range(1, 7)
        }

        # 「2. データ確認・微調整」の表（edited_df / grid_df / edo_grid_df）から必要項目のみ抽出
        ex_rows = extract_exhibition_and_course_rows(
            grid_df=edited_df,
            courses_by_pit=courses_by_pit,
            exhibition_by_course=True,
        )

        ex_payload = build_exhibition_payload(
            race_date=selected_date.strftime("%Y-%m-%d"),
            venue_name=selected_venue,
            race_no=selected_race_no,
            rows=ex_rows,
            logic_type="standard",  # 江戸川画面の場合は "edogawa"
        )

        ex_dir = Path(__file__).resolve().parents[1] / "exported_snapshots"
        saved_ex_path = save_exhibition_json_to_folder(payload=ex_payload, output_dir=ex_dir)
        st.session_state["last_exhibition_json_path"] = str(saved_ex_path)


    except Exception as e:
        st.error(f"計算エラーが発生しました: {e}")

# --- 予想スナップショット（JSON）ダウンロードエリア ---
if "std_last_saved_snapshot_path" in st.session_state:
    st.markdown("---")
    st.subheader("📁 予想スナップショット自動保存（JSON）")
    st.caption(f"直近反映レース: {st.session_state.get('std_last_saved_race_label', '')}")
    st.code(st.session_state["std_last_saved_snapshot_path"], language="text")

if "last_exhibition_json_path" in st.session_state:
    ex_path = Path(st.session_state["last_exhibition_json_path"])
    if ex_path.exists():
        st.caption(f"📄 展示・進入コースJSON出力先: `{ex_path}`")
        st.download_button(
            label=f"📥 {ex_path.name} をダウンロード",
            data=exhibition_file_to_json_bytes(ex_path),
            file_name=ex_path.name,
            mime="application/json",
            key=f"dl_exhibition_file_{ex_path.stem}",
        )