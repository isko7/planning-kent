package com.kenttransports.planning

import android.app.AlarmManager
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import java.time.LocalDateTime

/** Redessine les widgets, puis programme le prochain passage : à minuit, ou quand une mission commence ou finit. */
object Refresh {
    @Synchronized
    fun all(context: Context) {
        val store = Store(context)
        Widgets.draw(context, store)
        if (store.token != null) FetchJob.schedule(context)
        val alarms = context.getSystemService(AlarmManager::class.java)
        val step = PendingIntent.getBroadcast(context, 0, Intent(context, RefreshReceiver::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val planning = store.planning
        if (planning == null || !Widgets.any(context)) return alarms.cancel(step)
        // Sans réveiller le téléphone : un écran éteint n'a pas besoin d'être à jour.
        alarms.set(AlarmManager.RTC, next(planning, LocalDateTime.now(PARIS)).atZone(PARIS).toInstant().toEpochMilli() + 1000, step)
    }

    fun next(planning: Planning, now: LocalDateTime): LocalDateTime {
        val midnight = now.toLocalDate().plusDays(1).atStartOfDay()
        return planning.missions.flatMap { listOf(it.from, it.to) }.filter { it > now && it < midnight }.minOrNull() ?: midnight
    }
}

/** Alarme de Refresh, boutons des widgets, démarrage du téléphone, changement d'heure, mise à jour de l'appli. */
class RefreshReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == MOVE) {
            val (id, step) = intent.data?.pathSegments?.map { it.toInt() } ?: return
            val store = Store(context)
            store.setOffset(id, if (step == 0) 0 else store.offset(id) + step)
        }
        if (intent.action == PINNED) {   // ajouté depuis les réglages, chauffeur déjà choisi
            val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, 0)
            if (id != 0) Store(context).setDriver(id, intent.data?.lastPathSegment?.toInt() ?: 0)
        }
        if (intent.action == FETCH || intent.action == Intent.ACTION_BOOT_COMPLETED) FetchJob.now(context)
        Refresh.all(context)
    }

    companion object {
        const val MOVE = "com.kenttransports.planning.MOVE"
        const val PINNED = "com.kenttransports.planning.PINNED"
        const val FETCH = "com.kenttransports.planning.FETCH"
    }
}
