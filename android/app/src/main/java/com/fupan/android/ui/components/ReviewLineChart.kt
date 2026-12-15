package com.fupan.android.ui.components

import android.graphics.Paint as AndroidPaint
import android.graphics.Typeface
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fupan.android.ui.theme.FupanColors
import java.util.Locale
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

data class ChartSeries(
    val name: String,
    val color: Color,
    val values: List<Float?>,
    /** 仅单序列图表使用：折线下方 25% 透明度面积填充。 */
    val area: Boolean = false,
)

data class ChartHLine(
    val y: Float,
    val label: String,
    val color: Color,
)

/**
 * 自研 Compose 金融折线图（Canvas + pointerInput），支持：
 * - 单/多序列平滑折线（Catmull-Rom 转三次贝塞尔），单序列可选 25% 透明面积填充；
 * - floorZero：数量类 Y 轴下界锁 0；boldZero：0 位置加粗深灰基准线与加粗 0 标签；
 * - yRange：固定纵轴（如评分 0~10）；hLines：水平虚线阈值 + 左侧标签；
 * - 末点高亮实心圆（白描边）+ 最新数值标签；
 * - 手指按下/拖动吸附最近交易日，显示竖向虚线十字线、各序列圆点，并在绘图区右上角
 *   展示淡黄底色（#FFFEF2）读数面板。
 */
@Composable
fun ReviewLineChart(
    labels: List<String>,
    series: List<ChartSeries>,
    modifier: Modifier = Modifier,
    floorZero: Boolean = false,
    boldZero: Boolean = false,
    yRange: ClosedFloatingPointRange<Float>? = null,
    hLines: List<ChartHLine> = emptyList(),
    height: Dp = 190.dp,
) {
    var selectedIndex by remember(labels) { mutableStateOf<Int?>(null) }
    val density = LocalDensity.current
    val leftPx = with(density) { 46.dp.toPx() }
    val rightPx = with(density) { 12.dp.toPx() }
    val paints = remember(density) { ChartPaints(density) }
    val yBounds = remember(labels, series, floorZero, boldZero, yRange, hLines) {
        computeYRange(series, floorZero, boldZero, yRange, hLines)
    }

    Box(
        modifier = modifier
            .fillMaxWidth()
            .height(height)
            .clip(RoundedCornerShape(10.dp))
            .background(Color.White),
    ) {
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(height)
                .pointerInput(labels, series) {
                    if (labels.isEmpty()) return@pointerInput
                    awaitEachGesture {
                        val down = awaitFirstDown(requireUnconsumed = false)
                        fun snap(x: Float): Int {
                            if (labels.size <= 1) return 0
                            val usable = (size.width - leftPx - rightPx).coerceAtLeast(1f)
                            val ratio = ((x - leftPx) / usable).coerceIn(0f, 1f)
                            return (ratio * (labels.size - 1)).roundToInt().coerceIn(0, labels.lastIndex)
                        }
                        selectedIndex = snap(down.position.x)
                        down.consume()
                        while (true) {
                            val event = awaitPointerEvent()
                            val change = event.changes.firstOrNull { it.id == down.id } ?: break
                            if (!change.pressed) break
                            selectedIndex = snap(change.position.x)
                            change.consume()
                        }
                    }
                },
        ) {
            drawReviewChart(
                labels = labels,
                series = series,
                selectedIndex = selectedIndex,
                leftPx = leftPx,
                rightPx = rightPx,
                yBounds = yBounds,
                paints = paints,
                boldZero = boldZero,
                hLines = hLines,
            )
        }
    }
}

private data class YAxisBounds(val min: Float, val max: Float)

private class ChartPaints(density: Density) {
    val emptyPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        color = FupanColors.TextSecondary.toArgb()
        textSize = with(density) { 12.sp.toPx() }
        textAlign = AndroidPaint.Align.CENTER
    }
    val yPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        color = FupanColors.TextSecondary.toArgb()
        textSize = with(density) { 10.sp.toPx() }
        textAlign = AndroidPaint.Align.RIGHT
    }
    val xPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        color = FupanColors.TextSecondary.toArgb()
        textSize = with(density) { 10.sp.toPx() }
    }
    val hLineText = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        textSize = with(density) { 10.sp.toPx() }
        textAlign = AndroidPaint.Align.LEFT
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }
    val zeroPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        color = FupanColors.DarkGray.toArgb()
        textSize = with(density) { 11.sp.toPx() }
        textAlign = AndroidPaint.Align.RIGHT
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }
    val valuePaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        textSize = with(density) { 10.sp.toPx() }
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }
    val readoutPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
        textSize = with(density) { 10.5.sp.toPx() }
    }
}

private fun computeYRange(
    series: List<ChartSeries>,
    floorZero: Boolean,
    boldZero: Boolean,
    yRange: ClosedFloatingPointRange<Float>?,
    hLines: List<ChartHLine>,
): YAxisBounds? {
    val finite = ArrayList<Float>()
    series.forEach { s -> s.values.forEach { v -> if (v != null && v.isFinite()) finite.add(v) } }
    if (finite.isEmpty()) return null
    if (yRange != null && yRange.endInclusive > yRange.start) {
        return YAxisBounds(yRange.start, yRange.endInclusive)
    }
    var lo = finite.minOrNull() ?: 0f
    var hi = finite.maxOrNull() ?: 1f
    hLines.forEach {
        lo = min(lo, it.y)
        hi = max(hi, it.y)
    }
    if (floorZero) lo = 0f
    if (boldZero) {
        lo = min(lo, 0f)
        hi = max(hi, 0f)
    }
    if (hi - lo < 1e-6f) {
        if (floorZero && !boldZero) {
            lo = 0f
            hi = 1f
        } else if (boldZero) {
            if (lo >= 0f) {
                lo = 0f
                hi = 1f
            } else {
                hi = 0f
                lo -= 1f
            }
        } else {
            lo -= 1f
            hi += 1f
        }
    } else {
        val pad = (hi - lo) * 0.08f
        when {
            floorZero -> {
                lo = 0f
                hi += pad
            }
            boldZero -> {
                if (lo < 0f) lo -= pad
                if (hi > 0f) hi += pad
            }
            else -> {
                lo -= pad
                hi += pad
            }
        }
    }
    return YAxisBounds(lo, hi)
}

private fun DrawScope.drawReviewChart(
    labels: List<String>,
    series: List<ChartSeries>,
    selectedIndex: Int?,
    leftPx: Float,
    rightPx: Float,
    yBounds: YAxisBounds?,
    paints: ChartPaints,
    boldZero: Boolean,
    hLines: List<ChartHLine>,
) {
    val topPx = 12.dp.toPx()
    val bottomPx = 24.dp.toPx()
    val plotLeft = leftPx
    val plotTop = topPx
    val plotW = size.width - leftPx - rightPx
    val plotH = size.height - topPx - bottomPx
    if (plotW <= 1f || plotH <= 1f) return

    val emptyPaint = paints.emptyPaint
    if (labels.isEmpty() || yBounds == null) {
        drawContext.canvas.nativeCanvas.drawText(
            "暂无数据",
            plotLeft + plotW / 2f,
            plotTop + plotH / 2f + emptyPaint.textSize / 3f,
            emptyPaint,
        )
        return
    }

    // ---------------- 纵轴范围（已在 remember 中预计算缓存） ----------------
    val yMin = yBounds.min
    val yMax = yBounds.max
    val span = (yMax - yMin).takeIf { it > 1e-9f } ?: 1f
    fun xOf(index: Int): Float =
        if (labels.size <= 1) plotLeft + plotW / 2f
        else plotLeft + plotW * index / (labels.size - 1).toFloat()

    fun yOf(value: Float): Float = plotTop + (yMax - value) / span * plotH

    // ---------------- 网格与坐标轴 ----------------
    val gridStroke = 1.dp.toPx()
    val gridColor = FupanColors.GridLight
    val axisText = FupanColors.TextSecondary.toArgb()
    val yPaint = paints.yPaint
    yPaint.color = axisText
    yPaint.textAlign = AndroidPaint.Align.RIGHT
    val xPaint = paints.xPaint
    xPaint.color = axisText
    for (k in 0..4) {
        val value = yMax - span * k / 4f
        val y = plotTop + plotH * k / 4f
        drawLine(gridColor, Offset(plotLeft, y), Offset(plotLeft + plotW, y), strokeWidth = gridStroke)
        drawContext.canvas.nativeCanvas.drawText(
            axisLabel(value),
            plotLeft - 5.dp.toPx(),
            y + yPaint.textSize * 0.36f,
            yPaint,
        )
    }
    // X 轴首/中/末三个刻度标签
    val xBaseline = plotTop + plotH + 16.dp.toPx()
    val firstLabel = xLabel(labels.first())
    xPaint.textAlign = AndroidPaint.Align.LEFT
    drawContext.canvas.nativeCanvas.drawText(firstLabel, plotLeft, xBaseline, xPaint)
    if (labels.size > 2) {
        val mid = labels.size / 2
        xPaint.textAlign = AndroidPaint.Align.CENTER
        drawContext.canvas.nativeCanvas.drawText(xLabel(labels[mid]), xOf(mid), xBaseline, xPaint)
    }
    if (labels.size > 1) {
        xPaint.textAlign = AndroidPaint.Align.RIGHT
        drawContext.canvas.nativeCanvas.drawText(
            xLabel(labels.last()),
            plotLeft + plotW,
            xBaseline,
            xPaint,
        )
    }

    // ---------------- 水平阈值虚线（hLines） ----------------
    val hLineText = paints.hLineText
    for (h in hLines) {
        if (h.y < yMin - 1e-4f || h.y > yMax + 1e-4f) continue
        val y = yOf(h.y)
        drawLine(
            color = h.color.copy(alpha = 0.9f),
            start = Offset(plotLeft, y),
            end = Offset(plotLeft + plotW, y),
            strokeWidth = 1.2.dp.toPx(),
            pathEffect = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 4.dp.toPx()), 0f),
        )
        hLineText.color = h.color.toArgb()
        val labelY = if (y - plotTop < hLineText.textSize + 6.dp.toPx()) y + hLineText.textSize + 3.dp.toPx() else y - 4.dp.toPx()
        drawContext.canvas.nativeCanvas.drawText(h.label, plotLeft + 5.dp.toPx(), labelY, hLineText)
    }

    // ---------------- 0 位置加粗基准线与加粗 0 标签 ----------------
    if (boldZero && 0f >= yMin && 0f <= yMax) {
        val zeroY = yOf(0f)
        drawLine(
            color = FupanColors.DarkGray,
            start = Offset(plotLeft, zeroY),
            end = Offset(plotLeft + plotW, zeroY),
            strokeWidth = 2.4.dp.toPx(),
        )
        val zeroPaint = paints.zeroPaint
        zeroPaint.color = FupanColors.DarkGray.toArgb()
        zeroPaint.textAlign = AndroidPaint.Align.RIGHT
        // 用白色小底块遮住普通 "0" 刻度，再绘制加粗 0 标签
        drawRect(
            color = Color.White,
            topLeft = Offset(0f, zeroY - zeroPaint.textSize * 0.7f),
            size = Size(plotLeft - 2.dp.toPx(), zeroPaint.textSize * 1.4f),
        )
        drawContext.canvas.nativeCanvas.drawText(
            "0",
            plotLeft - 4.dp.toPx(),
            zeroY + zeroPaint.textSize * 0.36f,
            zeroPaint,
        )
    }

    // ---------------- 面积填充与折线（点数 > 120 时改用 lineTo 折线，保证 60fps） ----------------
    val zeroBaselineY = if (yMin <= 0f && 0f <= yMax) yOf(0f) else plotTop + plotH
    val smooth = labels.size <= 120
    for (s in series) {
        val segments = smoothSegments(s.values, labels.size, smooth, ::xOf, ::yOf)
        if (s.area) {
            for (seg in segments) {
                val pts = seg.points
                if (pts.size < 2) continue
                val fill = Path()
                fill.moveTo(pts.first().x, zeroBaselineY)
                fill.lineTo(pts.first().x, pts.first().y)
                if (smooth) {
                    for (i in 0 until pts.size - 1) {
                        val p0 = pts[(i - 1).coerceAtLeast(0)]
                        val p1 = pts[i]
                        val p2 = pts[i + 1]
                        val p3 = pts[(i + 2).coerceAtMost(pts.lastIndex)]
                        val c1 = Offset(p1.x + (p2.x - p0.x) / 6f, p1.y + (p2.y - p0.y) / 6f)
                        val c2 = Offset(p2.x - (p3.x - p1.x) / 6f, p2.y - (p3.y - p1.y) / 6f)
                        fill.cubicTo(c1.x, c1.y, c2.x, c2.y, p2.x, p2.y)
                    }
                } else {
                    for (i in 1 until pts.size) {
                        fill.lineTo(pts[i].x, pts[i].y)
                    }
                }
                fill.lineTo(pts.last().x, zeroBaselineY)
                fill.close()
                drawPath(fill, color = s.color.copy(alpha = 0.25f))
            }
        }
        for (seg in segments) {
            if (seg.points.size == 1) {
                drawCircle(s.color, radius = 2.4.dp.toPx(), center = seg.points.first())
            } else {
                drawPath(
                    path = seg.path,
                    color = s.color,
                    style = Stroke(
                        width = 1.9.dp.toPx(),
                        cap = StrokeCap.Round,
                        join = StrokeJoin.Round,
                    ),
                )
            }
        }
    }

    // ---------------- 末点高亮（白描边实心圆）+ 最新数值标签 ----------------
    val valuePaint = paints.valuePaint
    series.forEach { s ->
        val idx = s.values.indices.lastOrNull { it < labels.size && s.values[it]?.isFinite() == true } ?: return@forEach
        val v = s.values[idx]!!
        val x = xOf(idx)
        val y = yOf(v)
        drawCircle(Color.White, radius = 4.4.dp.toPx(), center = Offset(x, y))
        drawCircle(s.color, radius = 3.0.dp.toPx(), center = Offset(x, y))
        valuePaint.color = s.color.toArgb()
        val valueText = formatValue(v)
        val nearRight = x > plotLeft + plotW - 42.dp.toPx()
        valuePaint.textAlign = if (nearRight) AndroidPaint.Align.RIGHT else AndroidPaint.Align.LEFT
        val tx = if (nearRight) x - 7.dp.toPx() else x + 7.dp.toPx()
        val ty = if (y - plotTop < valuePaint.textSize + 8.dp.toPx()) y + valuePaint.textSize + 6.dp.toPx() else y - 7.dp.toPx()
        drawContext.canvas.nativeCanvas.drawText(valueText, tx, ty, valuePaint)
    }

    // ---------------- 手指交互：竖向虚线 + 各序列圆点 + 右上角读数面板 ----------------
    val sel = selectedIndex
    if (sel != null && sel in labels.indices) {
        val sx = xOf(sel)
        drawLine(
            color = FupanColors.TextSecondary.copy(alpha = 0.75f),
            start = Offset(sx, plotTop),
            end = Offset(sx, plotTop + plotH),
            strokeWidth = 1.dp.toPx(),
            pathEffect = PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 4.dp.toPx()), 0f),
        )
        for (s in series) {
            val v = s.values.getOrNull(sel)
            if (v != null && v.isFinite() && v >= yMin && v <= yMax) {
                val cy = yOf(v)
                drawCircle(Color.White, radius = 5.4.dp.toPx(), center = Offset(sx, cy))
                drawCircle(s.color, radius = 3.6.dp.toPx(), center = Offset(sx, cy))
            }
        }

        val panelPadH = 8.dp.toPx()
        val panelPadV = 6.dp.toPx()
        val lineH = 15.dp.toPx()
        val readoutPaint = paints.readoutPaint
        val panelLines = ArrayList<Pair<String, Color>>()
        panelLines.add(labels[sel] to FupanColors.Text)
        for (s in series) {
            val v = s.values.getOrNull(sel)
            val textValue = if (v == null || !v.isFinite()) "-" else formatValue(v)
            panelLines.add("${s.name} $textValue" to s.color)
        }
        var maxTextW = 0f
        panelLines.forEachIndexed { i, (text, _) ->
            readoutPaint.typeface = if (i == 0) Typeface.create(Typeface.DEFAULT, Typeface.BOLD) else Typeface.DEFAULT
            maxTextW = max(maxTextW, readoutPaint.measureText(text))
        }
        val panelW = (maxTextW + panelPadH * 2f).coerceAtMost(plotW - 8.dp.toPx())
        val panelH = panelPadV * 2f + lineH * panelLines.size
        val panelLeft = plotLeft + plotW - panelW - 4.dp.toPx()
        val panelTop = plotTop + 4.dp.toPx()
        val corner = CornerRadius(5.dp.toPx(), 5.dp.toPx())
        drawRoundRect(
            color = FupanColors.ReadoutBg,
            topLeft = Offset(panelLeft, panelTop),
            size = Size(panelW, panelH),
            cornerRadius = corner,
        )
        drawRoundRect(
            color = FupanColors.ReadoutBorder,
            topLeft = Offset(panelLeft, panelTop),
            size = Size(panelW, panelH),
            cornerRadius = corner,
            style = Stroke(width = 1.dp.toPx()),
        )
        panelLines.forEachIndexed { i, (text, color) ->
            readoutPaint.typeface = if (i == 0) Typeface.create(Typeface.DEFAULT, Typeface.BOLD) else Typeface.DEFAULT
            readoutPaint.color = color.toArgb()
            val baseline = panelTop + panelPadV + readoutPaint.textSize + i * lineH - 1.dp.toPx()
            drawContext.canvas.nativeCanvas.drawText(
                text,
                panelLeft + panelPadH,
                baseline,
                readoutPaint,
            )
        }
    }
}

private data class SmoothSegment(val points: List<Offset>, val path: Path)

private fun smoothSegments(
    rawValues: List<Float?>,
    count: Int,
    smooth: Boolean,
    xOf: (Int) -> Float,
    yOf: (Float) -> Float,
): List<SmoothSegment> {
    val out = ArrayList<SmoothSegment>()
    var current = ArrayList<Offset>()
    fun flush() {
        if (current.isEmpty()) return
        val pts = current.toList()
        val path = Path()
        path.moveTo(pts[0].x, pts[0].y)
        if (pts.size >= 2) {
            if (smooth) {
                for (i in 0 until pts.size - 1) {
                    val p0 = pts[(i - 1).coerceAtLeast(0)]
                    val p1 = pts[i]
                    val p2 = pts[i + 1]
                    val p3 = pts[(i + 2).coerceAtMost(pts.lastIndex)]
                    val c1 = Offset(p1.x + (p2.x - p0.x) / 6f, p1.y + (p2.y - p0.y) / 6f)
                    val c2 = Offset(p2.x - (p3.x - p1.x) / 6f, p2.y - (p3.y - p1.y) / 6f)
                    path.cubicTo(c1.x, c1.y, c2.x, c2.y, p2.x, p2.y)
                }
            } else {
                for (i in 1 until pts.size) {
                    path.lineTo(pts[i].x, pts[i].y)
                }
            }
        }
        out.add(SmoothSegment(pts, path))
        current = ArrayList()
    }
    for (i in 0 until count) {
        val v = rawValues.getOrNull(i)
        if (v != null && v.isFinite()) {
            current.add(Offset(xOf(i), yOf(v)))
        } else {
            flush()
        }
    }
    flush()
    return out
}

private fun axisLabel(value: Float): String {
    if (abs(value) < 1e-5f) return "0"
    val a = abs(value)
    return when {
        a >= 10000f -> String.format(Locale.US, "%.1f万", value / 10000f)
        a >= 100f -> String.format(Locale.US, "%.0f", value)
        else -> if (abs(value - value.roundToInt()) < 0.05f) {
            value.roundToInt().toString()
        } else {
            String.format(Locale.US, "%.1f", value)
        }
    }
}

private fun xLabel(label: String): String =
    if (label.length >= 10 && label[4] == '-' && label[7] == '-') label.substring(5, 10) else label

private fun formatValue(value: Float): String {
    if (abs(value) < 1e-5f) return "0"
    return if (abs(value - value.roundToInt()) < 0.005f) {
        String.format(Locale.US, "%d", value.roundToInt())
    } else {
        String.format(Locale.US, "%.2f", value)
    }
}
