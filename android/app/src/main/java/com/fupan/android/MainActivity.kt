package com.fupan.android

import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import com.fupan.android.ui.FupanAppRoot
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.theme.FupanTheme

class MainActivity : ComponentActivity() {
    private val viewModel: FupanViewModel by viewModels {
        FupanViewModel.factory((application as FupanApp).container.repository)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
        )
        setContent {
            FupanTheme {
                FupanAppRoot(viewModel)
            }
        }
    }
}
