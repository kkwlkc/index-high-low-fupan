package com.fupan.android.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ShowChart
import androidx.compose.material.icons.filled.AccountBalance
import androidx.compose.material.icons.filled.Checklist
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import com.fupan.android.domain.model.ChartPeriod
import com.fupan.android.ui.block.BlockScreen
import com.fupan.android.ui.components.SelectChip
import com.fupan.android.ui.index.IndexScreen
import com.fupan.android.ui.margin.MarginScreen
import com.fupan.android.ui.market.MarketScreen
import com.fupan.android.ui.operation.OperationScreen
import com.fupan.android.ui.settings.SettingsScreen
import com.fupan.android.ui.theme.FupanColors
import com.fupan.android.ui.util.readTextFromUri
import com.fupan.android.ui.util.writeTextToUri
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

private data class TabSpec(val route: String, val label: String, val icon: ImageVector)

private val TABS = listOf(
    TabSpec("market", "大盘", Icons.Default.Home),
    TabSpec("index", "指数", Icons.AutoMirrored.Filled.ShowChart),
    TabSpec("block", "板块", Icons.Default.GridView),
    TabSpec("margin", "两融", Icons.Default.AccountBalance),
    TabSpec("operation", "操作", Icons.Default.Checklist),
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FupanAppRoot(viewModel: FupanViewModel) {
    val navController = rememberNavController()
    val backStack by navController.currentBackStackEntryAsState()
    val route = backStack?.destination?.route ?: "market"
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val prefsLoaded by viewModel.prefsLoaded.collectAsStateWithLifecycle()
    val manifest by viewModel.manifest.collectAsStateWithLifecycle()
    val syncState by viewModel.syncState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val isSettings = route == "settings"
    var menuExpanded by remember { mutableStateOf(false) }
    var restored by rememberSaveable { mutableStateOf(false) }

    val createJsonLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null) {
            scope.launch {
                runCatching {
                    val text = viewModel.buildScoreBackupText()
                    writeTextToUri(context, uri, text)
                }.onSuccess { viewModel.notify("评分记录已导出：复盘_评分记录.json") }
                    .onFailure { viewModel.notify("导出失败：${it.message ?: "未知错误"}") }
            }
        }
    }
    val openJsonLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            scope.launch {
                runCatching { readTextFromUri(context, uri) }
                    .onSuccess { viewModel.importScoresJson(it) }
                    .onFailure { viewModel.notify("读取备份文件失败：${it.message ?: "未知错误"}") }
            }
        }
    }

    // 恢复上次停留页签（等 DataStore 首次读取完成，避免默认值覆盖历史偏好）
    LaunchedEffect(prefsLoaded, prefs.lastTab) {
        if (prefsLoaded && !restored) {
            restored = true
            val target = prefs.lastTab.takeIf { tab -> TABS.any { it.route == tab } } ?: "market"
            if (target != "market") {
                // 保留 startDestination 在栈底，底部导航的 popUpTo("market") 始终能命中
                navController.navigate(target) { launchSingleTop = true }
            }
        }
    }
    // 首次进入/恢复完成后，若距上次同步较久则静默增量同步（不阻塞本地缓存秒开）
    LaunchedEffect(prefsLoaded, restored) {
        if (prefsLoaded && restored) viewModel.syncIfStale()
    }
    // 全局消息 → Snackbar
    LaunchedEffect(Unit) {
        viewModel.messages.collectLatest { message ->
            snackbarHostState.showSnackbar(message, withDismissAction = true)
        }
    }

    Scaffold(
        containerColor = FupanColors.Bg,
        snackbarHost = { SnackbarHost(snackbarHostState) },
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = FupanColors.Bg,
                    scrolledContainerColor = FupanColors.Bg,
                ),
                navigationIcon = {
                    if (isSettings) {
                        IconButton(onClick = { navController.popBackStack() }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回", tint = FupanColors.Primary)
                        }
                    }
                },
                title = {
                    if (isSettings) {
                        Text(
                            "设置与备份",
                            fontSize = 19.sp,
                            fontWeight = FontWeight.Bold,
                            color = FupanColors.Text,
                        )
                    } else {
                        Column {
                            Text(
                                "复盘",
                                fontSize = 19.sp,
                                fontWeight = FontWeight.Bold,
                                color = FupanColors.Text,
                            )
                            val subtitle = manifest?.let { "数据至 ${it.latestTradingDate.ifBlank { "—" }} · ${it.version}" }
                                ?: "数据至 — · 点击同步获取数据"
                            Text(
                                subtitle,
                                fontSize = 11.sp,
                                color = FupanColors.TextSecondary,
                                maxLines = 1,
                            )
                        }
                    }
                },
                actions = {
                    if (!isSettings) {
                        IconButton(
                            onClick = { viewModel.sync(force = false) },
                            enabled = !syncState.syncing,
                        ) {
                            if (syncState.syncing) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(19.dp),
                                    color = FupanColors.Primary,
                                    strokeWidth = 2.dp,
                                )
                            } else {
                                Icon(
                                    Icons.Default.Refresh,
                                    contentDescription = "立即同步",
                                    tint = FupanColors.Primary,
                                )
                            }
                        }
                        Box {
                            IconButton(onClick = { menuExpanded = true }) {
                                Icon(
                                    Icons.Default.MoreVert,
                                    contentDescription = "导出/设置",
                                    tint = FupanColors.Primary,
                                )
                            }
                            DropdownMenu(
                                expanded = menuExpanded,
                                onDismissRequest = { menuExpanded = false },
                            ) {
                                DropdownMenuItem(
                                    text = { Text("设置与备份") },
                                    onClick = {
                                        menuExpanded = false
                                        navController.navigate("settings") { launchSingleTop = true }
                                    },
                                )
                                DropdownMenuItem(
                                    text = { Text("导出评分记录 JSON") },
                                    onClick = {
                                        menuExpanded = false
                                        createJsonLauncher.launch("复盘_评分记录.json")
                                    },
                                )
                                DropdownMenuItem(
                                    text = { Text("导入评分记录 JSON") },
                                    onClick = {
                                        menuExpanded = false
                                        openJsonLauncher.launch(arrayOf("application/json", "text/plain", "*/*"))
                                    },
                                )
                            }
                        }
                    }
                },
            )
        },
        bottomBar = {
            if (!isSettings) {
                NavigationBar(containerColor = FupanColors.Card, tonalElevation = 0.dp) {
                    TABS.forEach { tab ->
                        NavigationBarItem(
                            selected = route == tab.route,
                            onClick = {
                                if (route != tab.route) {
                                    viewModel.setLastTab(tab.route)
                                    navController.navigate(tab.route) {
                                        popUpTo("market") { saveState = true }
                                        launchSingleTop = true
                                        restoreState = true
                                    }
                                }
                            },
                            icon = { Icon(tab.icon, contentDescription = tab.label) },
                            label = { Text(tab.label, fontSize = 11.sp) },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = FupanColors.Primary,
                                selectedTextColor = FupanColors.Primary,
                                indicatorColor = FupanColors.Toolbar,
                                unselectedIconColor = FupanColors.TextSecondary,
                                unselectedTextColor = FupanColors.TextSecondary,
                            ),
                        )
                    }
                }
            }
        },
    ) { innerPadding ->
        Column(modifier = Modifier.padding(innerPadding).fillMaxSize()) {
            if (!isSettings) {
                Surface(color = FupanColors.Bg) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 3.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("图表周期", fontSize = 11.sp, color = FupanColors.TextSecondary)
                        Spacer(Modifier.width(8.dp))
                        ChartPeriod.entries.forEach { period ->
                            SelectChip(
                                text = period.label,
                                selected = prefs.chartPeriod == period,
                                onClick = { viewModel.setChartPeriod(period) },
                                modifier = Modifier.weight(1f).padding(horizontal = 2.dp),
                            )
                        }
                    }
                }
            }
            NavHost(
                navController = navController,
                startDestination = "market",
                modifier = Modifier.weight(1f).fillMaxWidth(),
            ) {
                composable("market") { MarketScreen(viewModel) }
                composable("index") { IndexScreen(viewModel) }
                composable("block") { BlockScreen(viewModel) }
                composable("margin") { MarginScreen(viewModel) }
                composable("operation") { OperationScreen(viewModel) }
                composable("settings") { SettingsScreen(viewModel) }
            }
        }
    }
}
