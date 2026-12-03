package com.lottoleader.app

import android.os.Bundle
import androidx.core.view.WindowCompat
import io.flutter.embedding.android.FlutterActivity

class MainActivity : FlutterActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        // Android 15(SDK 35)부터 기본인 전체 화면(edge-to-edge)을 이전 Android 버전에서도 똑같이 적용.
        // 화면 여백(인셋)은 Flutter 쪽 SafeArea/MediaQuery 가 처리합니다.
        WindowCompat.setDecorFitsSystemWindows(window, false)
        super.onCreate(savedInstanceState)
    }
}
