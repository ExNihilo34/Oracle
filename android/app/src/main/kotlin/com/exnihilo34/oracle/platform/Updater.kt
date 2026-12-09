package com.exnihilo34.oracle.platform

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.exnihilo34.oracle.BuildConfig
import com.exnihilo34.oracle.MainActivity
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.R
import com.exnihilo34.oracle.core.AndroidRelease
import com.exnihilo34.oracle.core.AppUpdates
import com.exnihilo34.oracle.core.Version
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.TimeUnit

/** What Settings → Updates shows. */
data class UpdateState(
    val phase: Phase = Phase.IDLE,
    val release: AndroidRelease? = null,
    val progress: Double = 0.0,
    val message: String = "",
    val lastCheck: Long = 0,
    val mode: String = "auto",
) {
    enum class Phase { IDLE, CHECKING, UP_TO_DATE, AVAILABLE, DOWNLOADING, READY, INSTALLING, FAILED }
}

/**
 * The app's own updates from GitHub releases (every app from GitHub updates itself; see docs/dev/SELF_UPDATE.md).
 * Checks every few hours (WorkManager) and when the app opens; downloads and checks the APK (core
 * AppUpdates), then hands it to Android's PackageInstaller. "auto" installs by itself when Android
 * allows that without asking (once Oracle installed itself the first time); otherwise a
 * notification and Settings offer "Install".
 */
class Updater(private val context: Context, private val store: AndroidStore, private val scope: CoroutineScope) {
    private val checker = AppUpdates.Checker("OracleAndroid/${BuildConfig.VERSION_NAME}").apply {
        etag = store.updateEtag
        cached = store.updateCache
    }
    private val _state = MutableStateFlow(UpdateState(lastCheck = store.lastCheck, mode = store.updateMode))
    val state: StateFlow<UpdateState> = _state
    private var job: Job? = null
    private val dir = File(context.cacheDir, "updates")

    val current: Version? = Version.parse(BuildConfig.VERSION_NAME)

    fun setMode(mode: String) {
        store.updateMode = mode
        _state.update { it.copy(mode = mode) }
        schedule(context)
    }

    /** Checks now (from Settings, or when the app opens at most every 3 hours). */
    fun check(userAsked: Boolean = false) {
        if (job?.isActive == true) return
        if (!userAsked && store.updateMode == "off") return
        if (!userAsked && System.currentTimeMillis() - store.lastCheck < 3 * 3600_000L) return
        job = scope.launch { run(userAsked, fromWorker = false) }
    }

    /** One check (and download, and install when allowed). Used by the worker too. */
    suspend fun run(userAsked: Boolean, fromWorker: Boolean) {
        _state.update { it.copy(phase = UpdateState.Phase.CHECKING, message = "") }
        val release = try {
            checker.latest(current).also {
                store.updateEtag = checker.etag
                store.updateCache = checker.cached
                store.lastCheck = System.currentTimeMillis()
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _state.update { it.copy(phase = UpdateState.Phase.FAILED, message = "Couldn't check for updates. ${e.message ?: ""}".trim()) }
            return
        }
        _state.update { it.copy(lastCheck = store.lastCheck) }
        if (release == null) {
            dir.deleteRecursively()
            _state.update { it.copy(phase = UpdateState.Phase.UP_TO_DATE, release = null) }
            return
        }
        if (!userAsked && store.skippedVersion == release.version.toString()) {
            _state.update { it.copy(phase = UpdateState.Phase.AVAILABLE, release = release) }
            return
        }
        _state.update { it.copy(phase = UpdateState.Phase.AVAILABLE, release = release) }
        if (store.updateMode == "ask" && !userAsked) {
            notifyReady(release, downloaded = false)
            return
        }
        val file = download(release) ?: return
        if (store.updateMode == "auto" || userAsked) {
            install(file, release, quiet = !userAsked)
        } else {
            notifyReady(release, downloaded = true)
        }
        if (fromWorker && _state.value.phase == UpdateState.Phase.READY) notifyReady(release, downloaded = true)
    }

    private suspend fun download(release: AndroidRelease): File? {
        _state.update { it.copy(phase = UpdateState.Phase.DOWNLOADING, progress = 0.0) }
        return try {
            checker.download(release, dir) { p -> _state.update { it.copy(progress = p) } }.also {
                _state.update { s -> s.copy(phase = UpdateState.Phase.READY, progress = 1.0) }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _state.update { it.copy(phase = UpdateState.Phase.FAILED, message = e.message ?: "The download failed.") }
            null
        }
    }

    /** "Install" in Settings or the notification. */
    fun installNow() {
        val release = _state.value.release ?: return
        scope.launch {
            val file = File(dir, release.apkName).takeIf { it.exists() } ?: download(release) ?: return@launch
            install(file, release, quiet = false)
        }
    }

    fun skip() {
        val release = _state.value.release ?: return
        store.skippedVersion = release.version.toString()
        NotificationManagerCompat.from(context).cancel(NOTIFY_READY)
        _state.update { it.copy(phase = UpdateState.Phase.IDLE) }
    }

    /** Android may ask to allow installing from this app first (Settings → Install unknown apps). */
    fun canInstall(): Boolean = context.packageManager.canRequestPackageInstalls()

    fun openInstallPermission() {
        val intent = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
    }

    private suspend fun install(file: File, release: AndroidRelease, quiet: Boolean) {
        // Android itself refuses an APK signed with another key; checking first gives a clear message.
        if (!sameSigner(file)) {
            file.delete()
            _state.update { it.copy(phase = UpdateState.Phase.FAILED, message = "The download isn't signed like this app, so it wasn't installed.") }
            return
        }
        val foreground = ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)
        if (quiet && foreground && OracleApp.instance.busy()) {
            // Not in the middle of a reply or a conversation: it waits for the next check.
            _state.update { it.copy(phase = UpdateState.Phase.READY) }
            return
        }
        if (!canInstall()) {
            _state.update { it.copy(phase = UpdateState.Phase.READY, message = NEEDS_PERMISSION) }
            if (!foreground) notifyReady(release, downloaded = true)
            return
        }
        _state.update { it.copy(phase = UpdateState.Phase.INSTALLING, message = "") }
        store.updatedFrom = BuildConfig.VERSION_NAME
        try {
            withContext(Dispatchers.IO) {
                val installer = context.packageManager.packageInstaller
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                    setAppPackageName(context.packageName)
                    if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
                    if (Build.VERSION.SDK_INT >= 34) setPackageSource(PackageInstaller.PACKAGE_SOURCE_DOWNLOADED_FILE)
                }
                val id = installer.createSession(params)
                installer.openSession(id).use { session ->
                    session.openWrite("oracle.apk", 0, file.length()).use { out ->
                        file.inputStream().use { it.copyTo(out) }
                        session.fsync(out)
                    }
                    val intent = Intent(context, InstallReceiver::class.java).putExtra("version", release.version.toString())
                    val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
                    val pending = PendingIntent.getBroadcast(context, id, intent, flags)
                    session.commit(pending.intentSender)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            store.updatedFrom = ""
            _state.update { it.copy(phase = UpdateState.Phase.FAILED, message = "The update couldn't be installed. ${e.message ?: ""}".trim()) }
        }
    }

    @Suppress("DEPRECATION")
    private fun sameSigner(file: File): Boolean = try {
        val pm = context.packageManager
        val flag = PackageManager.GET_SIGNING_CERTIFICATES
        val archive = pm.getPackageArchiveInfo(file.path, flag) ?: return false
        val mine = pm.getPackageInfo(context.packageName, flag)
        val theirs = archive.signingInfo?.apkContentsSigners?.map { it.toCharsString() }?.toSet().orEmpty()
        val ours = mine.signingInfo?.apkContentsSigners?.map { it.toCharsString() }?.toSet().orEmpty()
        archive.packageName == context.packageName && theirs.isNotEmpty() && theirs == ours
    } catch (_: Exception) {
        false
    }

    /** Called by InstallReceiver. */
    fun installResult(status: Int, message: String?) {
        when (status) {
            PackageInstaller.STATUS_SUCCESS -> _state.update { it.copy(phase = UpdateState.Phase.IDLE) }
            PackageInstaller.STATUS_FAILURE_ABORTED -> {
                store.updatedFrom = ""
                _state.update { it.copy(phase = UpdateState.Phase.READY, message = "") }
            }
            else -> {
                store.updatedFrom = ""
                _state.update { it.copy(phase = UpdateState.Phase.FAILED, message = "The update couldn't be installed. ${message ?: ""}".trim()) }
            }
        }
    }

    fun notifyReady(release: AndroidRelease, downloaded: Boolean) {
        channels(context)
        val open = PendingIntent.getActivity(
            context, 1, Intent(context, MainActivity::class.java).putExtra("openUpdates", true).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val text = if (downloaded) "Version ${release.version} is ready. Tap to install it." else "Version ${release.version} is available."
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Oracle update")
            .setContentText(text)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(NOTIFY_READY, notification)
        } catch (_: SecurityException) {
            // Notifications are off: Settings shows it instead.
        }
    }

    companion object {
        const val CHANNEL = "updates"
        const val NOTIFY_READY = 7
        const val NOTIFY_DONE = 8
        const val NEEDS_PERMISSION = "Allow Oracle to install updates: tap Install, then switch on \"Allow from this source\"."
        private const val WORK = "oracle-update-check"

        fun channels(context: Context) {
            val manager = context.getSystemService(NotificationManager::class.java)
            if (manager.getNotificationChannel(CHANNEL) == null) {
                manager.createNotificationChannel(NotificationChannel(CHANNEL, "Updates", NotificationManager.IMPORTANCE_DEFAULT))
            }
        }

        /** The check every 6 hours (only with a network). Off: no checks at all. */
        fun schedule(context: Context) {
            val store = AndroidStore(context)
            val wm = WorkManager.getInstance(context)
            if (store.updateMode == "off") {
                wm.cancelUniqueWork(WORK)
                return
            }
            val request = PeriodicWorkRequestBuilder<UpdateWorker>(6, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            wm.enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}

class UpdateWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as OracleApp
        if (app.store.updateMode == "off") return Result.success()
        app.updater.run(userAsked = false, fromWorker = true)
        return Result.success()
    }
}

/** Android's installer reports back: it may need the person to confirm, or it is done. */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            @Suppress("DEPRECATION")
            val confirm = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
            else intent.getParcelableExtra(Intent.EXTRA_INTENT)
            confirm?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            try {
                if (confirm != null) context.startActivity(confirm)
            } catch (_: Exception) {
                (context.applicationContext as? OracleApp)?.updater?.installResult(PackageInstaller.STATUS_FAILURE_ABORTED, null)
            }
            return
        }
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        (context.applicationContext as? OracleApp)?.updater?.installResult(status, message)
    }
}

/** The app was replaced by a newer version. */
class UpdatedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val store = AndroidStore(context)
        val from = store.updatedFrom
        store.updatedFrom = ""
        store.skippedVersion = ""
        Updater.schedule(context)
        if (from.isEmpty()) return
        Updater.channels(context)
        val open = PendingIntent.getActivity(
            context, 2, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, Updater.CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Oracle was updated")
            .setContentText("Now on version ${BuildConfig.VERSION_NAME} (was $from).")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(Updater.NOTIFY_DONE, notification)
        } catch (_: SecurityException) {
        }
    }
}
