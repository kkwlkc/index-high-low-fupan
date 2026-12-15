package com.fupan.android.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** 专业看盘灰蓝配色（沿用桌面版 theme.py / ops_view.py）。 */
object FupanColors {
    val Bg = Color(0xFFEEF1F5)
    val Card = Color(0xFFF7F9FB)
    val Panel = Color(0xFFFFFFFF)
    val Toolbar = Color(0xFFDDE3EA)
    val ChipBg = Color(0xFFE6EBF1)
    val Primary = Color(0xFF4A5A6A)
    val PrimaryDark = Color(0xFF3A4856)
    val Text = Color(0xFF1C1F26)
    val TextSecondary = Color(0xFF6B7684)
    val Grid = Color(0xFFD7DEE6)
    val GridLight = Color(0xFFE8EDF2)

    val Red = Color(0xFFD64541)
    val RedDark = Color(0xFFC0392B)
    val RedDeep = Color(0xFFB03A37)
    val Green = Color(0xFF1E8449)
    val Amber = Color(0xFFC87F0A)
    val Blue = Color(0xFF3A6696)
    val ChartBlue = Color(0xFF2F6FB0)
    val ChartGreen = Color(0xFF1E9E5A)
    val ChartAmber = Color(0xFFD98A1C)
    val ChartRed = Color(0xFFD64541)
    val DarkGray = Color(0xFF4A5560)

    val RedBg = Color(0xFFFFD9D9)
    val GreenBg = Color(0xFFC9ECC9)
    val YellowBg = Color(0xFFFFF59D)
    val RowOdd = Color(0xFFF2F5F8)

    val HighBg = Color(0xFFFDECEA)
    val MidBg = Color(0xFFFDF3E1)
    val LowBg = Color(0xFFEAF5EE)
    val EmptyText = Color(0xFF9AA5B1)

    val Select2 = Color(0xFFD64541)
    val Select1 = Color(0xFF3A6696)
    val Select0 = Color(0xFF1E8449)
    val ReadoutBg = Color(0xFFFFFEF2)
    val ReadoutBorder = Color(0xFFD8D2B0)
    val SnapshotBg = Color(0xFFE6EBF1)
}

private val FupanColorScheme = lightColorScheme(
    primary = FupanColors.Primary,
    onPrimary = Color.White,
    primaryContainer = FupanColors.Toolbar,
    onPrimaryContainer = FupanColors.PrimaryDark,
    secondary = FupanColors.Blue,
    onSecondary = Color.White,
    background = FupanColors.Bg,
    onBackground = FupanColors.Text,
    surface = FupanColors.Card,
    onSurface = FupanColors.Text,
    surfaceVariant = FupanColors.Toolbar,
    onSurfaceVariant = FupanColors.TextSecondary,
    outline = FupanColors.Grid,
    error = FupanColors.Red,
    onError = Color.White,
)

private val FupanTypography = Typography(
    titleLarge = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.Bold, color = FupanColors.Text),
    titleMedium = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.Bold, color = FupanColors.Text),
    titleSmall = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.Bold, color = FupanColors.Text),
    bodyLarge = TextStyle(fontSize = 15.sp, color = FupanColors.Text),
    bodyMedium = TextStyle(fontSize = 14.sp, color = FupanColors.Text),
    bodySmall = TextStyle(fontSize = 12.sp, color = FupanColors.TextSecondary),
    labelLarge = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 10.sp, fontWeight = FontWeight.Medium),
)

@Composable
fun FupanTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = FupanColorScheme,
        typography = FupanTypography,
        content = content,
    )
}
