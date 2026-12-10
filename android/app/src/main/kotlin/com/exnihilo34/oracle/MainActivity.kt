package com.exnihilo34.oracle

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.exnihilo34.oracle.platform.Permissions
import com.exnihilo34.oracle.ui.OracleRoot
import com.exnihilo34.oracle.ui.theme.OracleTheme
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow

class MainActivity : ComponentActivity() {
    private var pending: CompletableDeferred<Boolean>? = null
    private val permissionLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        pending?.complete(granted)
        pending = null
    }

    /** Set when a notification asked to open Settings → Updates. */
    val openUpdates = MutableStateFlow(false)

    private val app get() = application as OracleApp

    private val lifecycleObserver = object : DefaultLifecycleObserver {
        override fun onStart(owner: LifecycleOwner) {
            app.session.becameActive()
            app.updater.check()
        }

        override fun onStop(owner: LifecycleOwner) {
            // Like the iPhone app: a voice conversation and voice typing end in the background.
            app.talk.end()
            app.dictation.cancel()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        Permissions.asker = { permission ->
            val waiting = CompletableDeferred<Boolean>()
            pending?.complete(false)
            pending = waiting
            permissionLauncher.launch(permission)
            waiting.await()
        }
        app.platform.hapticHandler = { kind ->
            val constant = when (kind) {
                "success" -> if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.VIRTUAL_KEY
                "error" -> if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.REJECT else HapticFeedbackConstants.LONG_PRESS
                "selection" -> HapticFeedbackConstants.CLOCK_TICK
                else -> HapticFeedbackConstants.KEYBOARD_TAP
            }
            window.decorView.performHapticFeedback(constant)
        }
        app.keepScreenOn = { on ->
            if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        ProcessLifecycleOwner.get().lifecycle.addObserver(lifecycleObserver)
        handle(intent)
        if (Build.VERSION.SDK_INT >= 33 && savedInstanceState == null) {
            registerForActivityResult(ActivityResultContracts.RequestPermission()) {}.let { notifications ->
                if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED &&
                    app.store.token != null
                ) notifications.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        setContent {
            OracleTheme {
                OracleRoot(app = app, openUpdates = openUpdates)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent?) {
        if (intent?.getBooleanExtra("openUpdates", false) == true) openUpdates.value = true
        // A pairing link handed over by another app (or adb in the build's emulator test): it only
        // fills in the Connect screen; the person still taps Connect.
        intent?.getStringExtra("pairing")?.let { app.pairing.value = it }
    }

    override fun onDestroy() {
        ProcessLifecycleOwner.get().lifecycle.removeObserver(lifecycleObserver)
        Permissions.asker = null
        app.platform.hapticHandler = null
        app.keepScreenOn = {}
        super.onDestroy()
    }
}
