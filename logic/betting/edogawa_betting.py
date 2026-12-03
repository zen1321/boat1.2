from typing import Any, Dict, List


def generate_edogawa_formation(
    boat_scores: Dict[int, float],
    weather_info: Dict[str, Any],
    second_third_gap_threshold: float = 2.0,
) -> Dict[str, Any]:
    """
    各艇の総合スコアと江戸川の気象・水面コンディション（潮、波速等）を基に、
    専用の3連単フォーメーションおよび信頼度を算出して返す。
    """
    if not boat_scores or len(boat_scores) < 3:
        raise ValueError("最低3艇分のスコアデータが必要です。")

    # スコアが高い順にソート [(艇番号, スコア), ...]
    sorted_boats = sorted(boat_scores.items(), key=lambda x: x[1], reverse=True)

    rank1_boat, rank1_score = sorted_boats[0]
    rank2_boat, rank2_score = sorted_boats[1]
    _, rank3_score = sorted_boats[2]

    tide = str(weather_info.get("tide_direction", ""))
    wave_speed = str(weather_info.get("wave_speed", "無"))

    score_1_2 = rank1_score - rank2_score
    score_2_3 = rank2_score - rank3_score

    # 【1着の選定】原則は最高スコア艇
    # 江戸川の特殊条件：下げ潮かつ波速が「強」または「弱」で、1位と2位が僅差（<= 1.5pt）の場合の逆転考慮
    chassis_1st = rank1_boat
    if "下げ潮" in tide and wave_speed in ["弱", "強"]:
        if score_1_2 <= 1.5:
            chassis_1st = rank2_boat

    # 1着に選ばれた艇を除いたリスト（スコア降順）
    other_boats = [(boat, score) for boat, score in sorted_boats if boat != chassis_1st]
    _, ref_score = other_boats[0]

    # 【2着の選定】
    if score_1_2 > 2.0:
        # 1位と2位の差が2pt超：1着固定とし、2番目に成績の良い艇を基準に2pt以下を含める
        candidates_2nd = [
            boat for boat, score in other_boats
            if (ref_score - score) <= 2.0
        ]
    else:
        # 従来通り2位のスコアから2.0pt以内
        candidates_2nd = [
            boat for boat, score in other_boats
            if (rank2_score - score) <= 2.0 or score >= (rank2_score - 2.0)
        ]

    # 【3着の選定】
    if score_2_3 > second_third_gap_threshold:
        # 2位と3位の差が大きい場合：3着は流す（1着以外の全艇）
        candidates_3rd = [boat for boat, _ in other_boats]
    elif score_1_2 > 2.0:
        # 1位と2位の差が2pt超：2番目に成績の良い艇を基準に4pt以下を含める
        candidates_3rd = [
            boat for boat, score in other_boats
            if (ref_score - score) <= 4.0
        ]
    else:
        # 従来通り2位のスコアから4.0pt以内
        candidates_3rd = [
            boat for boat, score in other_boats
            if (rank2_score - score) <= 4.0 or score >= (rank2_score - 4.0)
        ]

    candidates_2nd = list(dict.fromkeys(candidates_2nd))
    candidates_3rd = list(dict.fromkeys(candidates_3rd))

    # 候補が空になるのを防ぐ安全ガード
    if not candidates_2nd:
        candidates_2nd = [other_boats[0][0]]
    if not candidates_3rd:
        candidates_3rd = [boat for boat, _ in other_boats]

    # 【買い目（3連単フォーメーション）の生成】
    tickets: List[str] = []
    for b2 in candidates_2nd:
        for b3 in candidates_3rd:
            if b2 != b3:
                tickets.append(f"{chassis_1st}-{b2}-{b3}")

    # もし b2 == b3 しか残らなかった場合でも最低1点生成する保険
    if not tickets:
        fallback_3rd = [boat for boat, _ in other_boats if boat != candidates_2nd[0]]
        if fallback_3rd:
            tickets.append(f"{chassis_1st}-{candidates_2nd[0]}-{fallback_3rd[0]}")

    # 信頼度の判定
    if wave_speed == "強" or score_1_2 < 1.0:
        confidence = "LOW"
        policy = "難水面・大混戦のため、フォーメーションを広めに回収率重視で狙います。"
    elif wave_speed == "弱" or (1.0 <= score_1_2 < 2.5):
        confidence = "MEDIUM"
        policy = "上位拮抗の展開。軸を信頼しつつ相手を少し手広く押さえます。"
    else:
        confidence = "HIGH"
        policy = "スコア差がついており本命サイド中心の組み立て。"

    total_combos = len(tickets)
    weight_per_bet = round(100 / total_combos, 1) if total_combos > 0 else 0.0
    formatted_bets = [
        {"bet": t, "weight": weight_per_bet}
        for t in tickets
    ]

    return {
        "confidence": confidence,
        "primary_development": f"江戸川水面 (波:{wave_speed}, 潮:{tide})",
        "development_rank": "A" if confidence == "HIGH" else ("B" if confidence == "MEDIUM" else "C"),
        "betting_policy": policy,
        "recommended_bets": formatted_bets,
        "chassis_1st": chassis_1st,
        "candidates_2nd": candidates_2nd,
        "candidates_3rd": candidates_3rd,
    }