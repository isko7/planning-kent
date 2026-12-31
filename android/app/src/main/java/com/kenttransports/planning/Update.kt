package com.kenttransports.planning

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.IntentCompat

/** Nouvelle version : annoncée par une notification, téléchargée depuis GitHub et installée d'un appui. Android refuse un fichier
    qui n'est pas signé avec la même clé. */
object Update {
    private const val CHANNEL = "update"
    private const val ID = 1

    fun available(store: Store) = store.available > BuildConfig.VERSION_CODE

    private fun allowed(context: Context) = context.getSystemService(NotificationManager::class.java).areNotificationsEnabled() &&
        (Build.VERSION.SDK_INT < 33 || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)

    fun announce(context: Context) {
        val store = Store(context)
        val manager = context.getSystemService(NotificationManager::class.java)
        if (!available(store)) return manager.cancel(ID)
        if (store.announced == store.available || !allowed(context)) return
        store.announced = store.available
        manager.createNotificationChannel(NotificationChannel(CHANNEL, context.getString(R.string.channel_update), NotificationManager.IMPORTANCE_DEFAULT))
        manager.notify(ID, Notification.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_bus)
            .setColor(0xFFD6293A.toInt())
            .setContentTitle(context.getString(R.string.update_available))
            .setContentText(context.getString(R.string.update_tap))
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, 0, Intent(context, SettingsActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .build())
    }

    /** Télécharge et installe. Jamais sur le fil principal. */
    fun install(context: Context) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName)
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        val id = installer.createSession(params)
        try {
            installer.openSession(id).use { session ->
                val http = Fetch.open("$RELEASE/planning-kent.apk")
                try {
                    check(http.responseCode == 200) { "HTTP ${http.responseCode}" }
                    val size = http.contentLengthLong
                    session.openWrite("planning-kent.apk", 0, size).use { out ->
                        val copied = http.inputStream.use { it.copyTo(out) }
                        check(size < 0 || copied == size) { "téléchargement incomplet" }
                        session.fsync(out)
                    }
                } finally {
                    http.disconnect()
                }
                val intent = Intent(context, InstallReceiver::class.java).setPackage(context.packageName)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0   // Android y ajoute le résultat
                session.commit(PendingIntent.getBroadcast(context, id, intent, flags).intentSender)
            }
        } catch (e: Exception) {
            runCatching { installer.abandonSession(id) }
            throw e
        }
    }
}

/** Android demande une confirmation : on ouvre sa fenêtre. */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE) != PackageInstaller.STATUS_PENDING_USER_ACTION) return
        val confirm = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java) ?: return
        context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}
