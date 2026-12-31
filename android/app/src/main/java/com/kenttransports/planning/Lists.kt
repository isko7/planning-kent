package com.kenttransports.planning

import android.content.Context
import android.content.Intent
import android.view.View
import android.widget.RemoteViews
import android.widget.RemoteViewsService
import androidx.core.net.toUri
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Contenu des widgets qui défilent : missions à venir, vols à suivre, missions à vérifier. */
object Lists {
    val KINDS = setOf(Kind.LIST, Kind.FLIGHTS, Kind.CHECK)
    private const val MOST = 80
    private val DAY = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.FRANCE)

    fun rows(context: Context, scene: Scene, kind: Kind): List<RemoteViews> {
        val planning = scene.planning ?: return emptyList()
        if (!planning.allowed || kind.adminOnly && !planning.admin) return emptyList()
        val coming = scene.missions.filter { it.to > scene.now }.sortedWith(compareBy({ it.date }, { it.from }))
        return when (kind) {
            Kind.LIST -> byDay(context, scene, coming.take(MOST)) { mission(context, scene, it, scene.several) }
            Kind.FLIGHTS -> byDay(context, scene, coming.filter { it.flight?.fr24?.isNotEmpty() == true }) { flight(context, scene, it, it.flight!!) }
            Kind.CHECK -> planning.alerts.map { alert(context, it) } +
                byDay(context, scene, coming.filter { it.check.isNotEmpty() }) { mission(context, scene, it, driver = true, it.check.joinToString(" · ")) }
            else -> emptyList()
        }
    }

    private fun byDay(context: Context, scene: Scene, missions: List<Mission>, row: (Mission) -> RemoteViews) =
        missions.groupBy { it.date }.flatMap { (day, list) -> listOf(day(context, scene, day)) + list.map(row) }

    private fun day(context: Context, scene: Scene, day: LocalDate): RemoteViews {
        val date = day.format(DAY)
        val text = when (day) {
            scene.today -> context.getString(R.string.today) + " · " + date
            scene.today.plusDays(1) -> context.getString(R.string.tomorrow) + " · " + date
            else -> date.replaceFirstChar { it.titlecase(Locale.FRANCE) }
        }
        return RemoteViews(context.packageName, if (day == scene.today) R.layout.item_today else R.layout.item_day).apply { setTextViewText(R.id.day, text) }
    }

    private fun mission(context: Context, scene: Scene, m: Mission, driver: Boolean, warning: String = "") = RemoteViews(context.packageName, R.layout.item_mission).apply {
        setInt(R.id.bar, "setBackgroundColor", m.color)
        setTextViewText(R.id.start, m.start?.format(Grid.HM) ?: "—")
        setTextViewText(R.id.end, m.end?.format(Grid.HM).orEmpty())
        setViewVisibility(R.id.end, if (m.timed) View.VISIBLE else View.GONE)
        setTextViewText(R.id.name, m.label)
        val detail = listOf(m.driver.takeIf { driver }.orEmpty(), m.vehicle).filter { it.isNotEmpty() }.joinToString(" · ")
        setTextViewText(R.id.detail, detail)
        setViewVisibility(R.id.detail, if (detail.isEmpty()) View.GONE else View.VISIBLE)
        setTextViewText(R.id.warning, warning)
        setViewVisibility(R.id.warning, if (warning.isEmpty()) View.GONE else View.VISIBLE)
        setTextViewText(R.id.flight, m.flight?.run { "$icon $number" }.orEmpty())
        setViewVisibility(R.id.flight, if (m.flight == null || warning.isNotEmpty()) View.GONE else View.VISIBLE)
        open(R.id.item, m.url)
    }

    private fun flight(context: Context, scene: Scene, m: Mission, f: Flight) = RemoteViews(context.packageName, R.layout.item_flight).apply {
        setInt(R.id.bar, "setBackgroundColor", m.color)
        setTextViewText(R.id.flight, listOf("${f.icon} ${f.number}", f.time).filter { it.isNotBlank() }.joinToString(" · "))
        setTextViewText(R.id.detail, listOf(f.city, m.label, m.driver.takeIf { scene.several }.orEmpty()).filter { it.isNotEmpty() }.joinToString(" · "))
        setViewVisibility(R.id.adp, if (f.adp.isEmpty()) View.GONE else View.VISIBLE)
        open(R.id.item, f.url)
        open(R.id.fr24, f.fr24)
        if (f.adp.isNotEmpty()) open(R.id.adp, f.adp)
    }

    private fun alert(context: Context, a: Alert) = RemoteViews(context.packageName, R.layout.item_alert).apply {
        setTextViewText(R.id.alert, a.text)
        open(R.id.alert, a.url)
    }

    private fun RemoteViews.open(view: Int, url: String) =
        setOnClickFillInIntent(view, Intent().setData((if (url.startsWith("/")) SITE + url else url).toUri()))
}

/** Android demande les lignes une à une. */
class ListService : RemoteViewsService() {
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory {
        val (kind, id) = intent.data!!.pathSegments
        return ListFactory(applicationContext, Kind.valueOf(kind), id.toInt())
    }
}

class ListFactory(private val context: Context, private val kind: Kind, private val id: Int) : RemoteViewsService.RemoteViewsFactory {
    private var rows: List<RemoteViews> = emptyList()

    override fun onCreate() {}
    override fun onDataSetChanged() { rows = Lists.rows(context, Widgets.scene(Store(context), id), kind) }
    override fun onDestroy() {}
    override fun getCount() = rows.size
    override fun getViewAt(position: Int) = rows.getOrNull(position)
    override fun getLoadingView(): RemoteViews? = null
    override fun getViewTypeCount() = 5
    override fun getItemId(position: Int) = position.toLong()
    override fun hasStableIds() = false
}
