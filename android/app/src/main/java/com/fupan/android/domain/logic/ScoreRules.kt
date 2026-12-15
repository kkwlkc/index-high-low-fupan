package com.fupan.android.domain.logic

/** 评分档位：≥5 暖红 / 2-4 琥珀橙 / 0-1 冷绿 / 未评。 */
enum class ScoreTier { HIGH, MID, LOW }

data class ScoreOption(val label: String, val score: Int)

data class ScoreDimension(
    val key: String,
    val title: String,
    val options: List<ScoreOption>,
    val description: String,
)

/**
 * 短线操作纪律：5 项市场环境评分，每项 2/1/0 分，满分 10 分。
 * 口径与桌面版 ui/ops_view.py 完全一致。
 */
object ScoreRules {
    const val MAX_SCORE = 10
    const val INVEST_LINE = 5
    const val TRIAL_LINE = 2

    val DIMENSIONS: List<ScoreDimension> = listOf(
        ScoreDimension(
            key = "mood",
            title = "①市场情绪",
            options = listOf(ScoreOption("强", 2), ScoreOption("中", 1), ScoreOption("弱", 0)),
            description = "高度（连板高度、趋势高度），宽度（板块数量、题材数量、涉及个股容量），强度（上涨幅度和上涨数量）",
        ),
        ScoreDimension(
            key = "trend",
            title = "②市场趋势",
            options = listOf(ScoreOption("上涨", 2), ScoreOption("震荡", 1), ScoreOption("下跌", 0)),
            description = "范围波动，振幅（缓慢、中等还是加速）",
        ),
        ScoreDimension(
            key = "volume",
            title = "③市场量能",
            options = listOf(ScoreOption("增量", 2), ScoreOption("存量", 1), ScoreOption("减量", 0)),
            description = "波动、速率、基础（什么样的形式增量、什么级别的存量、减量速度情况）",
        ),
        ScoreDimension(
            key = "direction",
            title = "④市场方向",
            options = listOf(ScoreOption("容易", 2), ScoreOption("博弈", 1), ScoreOption("剧烈", 0)),
            description = "趋势（m5、m20）、连板（情绪加小票）、轮动（n型、反包）、超跌（修复）、加速（极致行情）；容易参与、市场博弈中、剧烈变化难以捉摸",
        ),
        ScoreDimension(
            key = "profit",
            title = "⑤市场收益",
            options = listOf(ScoreOption("正", 2), ScoreOption("中", 1), ScoreOption("负", 0)),
            description = "正反馈、负反馈；参与的收获和代价",
        ),
    )

    val KEYS: List<String> = DIMENSIONS.map { it.key }

    const val KIND_JUDGEMENT = "判断性（模拟买入）"
    const val KIND_PARTICIPATION = "参与性（实际买入）"
    val KINDS: List<String> = listOf(KIND_JUDGEMENT, KIND_PARTICIPATION)

    fun isValidScore(score: Int?): Boolean = score == 0 || score == 1 || score == 2

    fun isComplete(scores: Map<String, Int>): Boolean =
        KEYS.all { isValidScore(scores[it]) } && scores.keys.all { it in KEYS }

    /** 已选有效项的合计（用于评分弹窗实时显示；完整评分才可用于落库）。 */
    fun partialTotal(scores: Map<String, Int>): Int =
        KEYS.sumOf { key -> scores[key]?.takeIf { isValidScore(it) } ?: 0 }

    fun total(scores: Map<String, Int>): Int {
        require(isComplete(scores)) { "scores must contain all 5 dimensions with 0/1/2" }
        return KEYS.sumOf { scores.getValue(it) }
    }

    fun verdict(total: Int): String = when {
        total >= INVEST_LINE -> "投入(10-20%)"
        total >= TRIAL_LINE -> "试错(5%)"
        else -> "观望"
    }

    fun shortVerdict(total: Int): String = verdict(total).substringBefore("(")

    fun advice(total: Int, kind: String = ""): String = when {
        total >= INVEST_LINE -> "投入：仓位占总体 10-20%"
        total >= TRIAL_LINE -> buildString {
            append("试错：仓位占总体 5%")
            if (kind.startsWith("判断性")) {
                append("；判断性试错仅模拟买入，市场预期参考按参与性的一半计")
            }
        }
        else -> "观望：暂不开仓，等评分回到 2 分以上"
    }

    fun tier(total: Int): ScoreTier = when {
        total >= INVEST_LINE -> ScoreTier.HIGH
        total >= TRIAL_LINE -> ScoreTier.MID
        else -> ScoreTier.LOW
    }

    fun optionLabel(key: String, score: Int?): String {
        val dim = DIMENSIONS.firstOrNull { it.key == key } ?: return "-"
        if (!isValidScore(score)) return "-"
        return dim.options.firstOrNull { it.score == score }?.label ?: "-"
    }

    fun normalizeKind(kind: String?): String = if (kind in KINDS) kind!! else KIND_PARTICIPATION
}
