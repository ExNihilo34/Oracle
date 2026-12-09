package com.exnihilo34.oracle.platform

import android.content.Context
import android.os.SystemClock
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityManager
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import com.exnihilo34.oracle.core.Platform

/** The clock, reduce-motion, haptics and TalkBack announcements for the shared core. */
class AndroidPlatform(private val context: Context) : Platform {
    /** Set by the activity: performs a haptic of a kind ("send", "success", "selection", ...). */
    var hapticHandler: ((String) -> Unit)? = null

    override fun logError(e: Throwable) {
        android.util.Log.w("Oracle", "Unexpected error", e)
    }

    override fun nowMs(): Double = SystemClock.elapsedRealtimeNanos() / 1_000_000.0

    override fun typesOut(): Boolean {
        val scale = Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f)
        val foreground = ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)
        return scale > 0f && foreground
    }

    override fun haptic(kind: String) {
        hapticHandler?.invoke(kind)
    }

    override fun announce(text: String) {
        val manager = context.getSystemService(AccessibilityManager::class.java) ?: return
        if (!manager.isEnabled || text.isBlank()) return
        @Suppress("DEPRECATION")
        val event = AccessibilityEvent.obtain(AccessibilityEvent.TYPE_ANNOUNCEMENT)
        event.text.add(text)
        manager.sendAccessibilityEvent(event)
    }
}
