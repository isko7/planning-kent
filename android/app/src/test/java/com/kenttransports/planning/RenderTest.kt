package com.kenttransports.planning

import android.app.Application
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.RemoteViews
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.YearMonth

/** Règles des missions, et rendu réel des widgets : images dans app/build/rendu (les aperçus de la liste des widgets en viennent). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [36], qualifiers = "fr-w411dp-h890dp-xxhdpi", application = Application::class)
class RenderTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()

    private fun views(scene: Scene, kind: Kind, w: Int = kind.w, h: Int = kind.h) = Widgets.views(context, scene, kind, 7, w.toFloat(), h.toFloat())

    private fun lay(view: View, w: Int, h: Int) = view.apply {
        val d = context.resources.displayMetrics.density
        measure(View.MeasureSpec.makeMeasureSpec((w * d).toInt(), View.MeasureSpec.EXACTLY), if (h == 0) View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED) else View.MeasureSpec.makeMeasureSpec((h * d).toInt(), View.MeasureSpec.EXACTLY))
        layout(0, 0, measuredWidth, measuredHeight)
    }

    /** Le widget tel qu'il s'affiche. Une liste est remplie avec ses lignes, comme le fait Android. */
    private fun show(views: RemoteViews, rows: List<RemoteViews>?, w: Int, h: Int): View {
        val view = views.apply(context, FrameLayout(context))
        view.findViewById<ListView>(R.id.list)?.let { list ->
            val parent = list.parent as ViewGroup
            val stack = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
            rows!!.forEach { stack.addView(it.apply(context, stack)) }
            list.visibility = View.GONE
            parent.addView(stack)
            view.findViewById<View>(R.id.empty).visibility = if (rows.isEmpty()) View.VISIBLE else View.GONE
        }
        return lay(view, w, h)
    }

    private fun save(name: String, scene: Scene, kind: Kind, w: Int = kind.w, h: Int = kind.h): View {
        val view = show(views(scene, kind, w, h), if (kind in Lists.KINDS) Lists.rows(context, scene, kind) else null, w, h)
        val bitmap = Bitmap.createBitmap(view.measuredWidth, view.measuredHeight, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bitmap))
        File("build/rendu").mkdirs()
        File("build/rendu/$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        return view
    }

    private fun texts(view: View): List<String> = if (view is ViewGroup) (0 until view.childCount).flatMap { texts(view.getChildAt(it)) }
        else if (view is TextView && view.visibility == View.VISIBLE) listOf(view.text.toString()) else emptyList()

    @Test fun reading() {
        val p = Planning.parse(Sample.json())
        assertTrue(p.admin); assertEquals(4, p.drivers.size); assertEquals(1, p.alerts.size)
        val (navette, transfert, musee, circuit, nuit) = p.missions
        assertEquals(LocalDateTime.parse("2027-03-10T06:30"), navette.from); assertEquals(LocalDateTime.parse("2027-03-10T12:45"), navette.to)
        assertEquals("XX 1234", transfert.flight!!.number); assertEquals(listOf("Pas envoyée au chauffeur"), transfert.check)
        assertEquals("SORTIE MUSEE *", musee.label); assertFalse(musee.timed); assertEquals(LocalDateTime.parse("2027-03-11T00:00"), musee.to)
        assertEquals("26CIRCUIT", circuit.label)
        assertEquals(LocalDateTime.parse("2027-03-12T02:15"), nuit.to)   // se termine le lendemain
        assertTrue(p.of(2).all { it.driverId == 2 }); assertEquals(p.missions.size, p.of(0).size)
    }

    @Test fun weeks() {
        assertEquals(LocalDate.parse("2027-03-01"), Grid.weeks(YearMonth.of(2027, 3)).first()); assertEquals(5, Grid.weeks(YearMonth.of(2027, 3)).size)
        assertEquals(4, Grid.weeks(YearMonth.of(2027, 2)).size); assertEquals(6, Grid.weeks(YearMonth.of(2027, 5)).size)
    }

    /** Prochain moment où un widget change : fin de la mission en cours, puis début de la suivante, puis minuit. */
    @Test fun changes() {
        val p = Planning.parse(Sample.json())
        fun next(at: String) = Refresh.next(p, LocalDateTime.parse("2027-03-10T$at")).toString()
        assertEquals("2027-03-10T12:45", next("10:20")); assertEquals("2027-03-10T14:15", next("12:45")); assertEquals("2027-03-11T00:00", next("19:00"))
    }

    @Test fun upcoming() {
        fun shown(at: String, driver: Int = 0) = texts(show(views(Sample.scene(now = LocalDateTime.parse(at), driver = driver), Kind.NEXT), null, 340, 160))
        val running = shown("2027-03-10T10:20")
        assertTrue(running.toString(), "En cours, jusqu'à 12:45" in running && "NAVETTE STADE" in running && "DEMO Alix · AA-123-AA" in running && "Y aller" in running)
        // Sans horaire, une mission du jour ne passe pas devant celle de l'après-midi.
        assertTrue("TRANSFERT 12 R" in shown("2027-03-10T13:00")); assertTrue("SORTIE MUSEE *" in shown("2027-03-10T20:00"))
        assertTrue("SORTIE MUSEE *" in shown("2027-03-10T10:20", driver = 3))
        val night = shown("2027-03-12T01:00", driver = 1)
        assertTrue(night.toString(), "CIRCUIT NORD A" in night && "En cours, jusqu'à 02:15" in night && "🛫 XX 567 · 23:55 · Exempleville" in night)
    }

    @Test fun lists() {
        fun rows(scene: Scene, kind: Kind) = Lists.rows(context, scene, kind).flatMap { texts(it.apply(context, FrameLayout(context))) }
        val scene = Sample.scene()
        val all = rows(scene, Kind.LIST)
        assertTrue(all.toString(), "Aujourd'hui · mercredi 10 mars" in all && "Demain · jeudi 11 mars" in all && "Vendredi 12 mars" in all && "EXEMPLE Sam · BB-456-BB" in all)
        val check = rows(scene, Kind.CHECK)
        assertTrue(check.toString(), "2 contrôles techniques à faire" in check && "Brouillon · Sans véhicule · Sans horaire" in check && "26CIRCUIT" !in check)
        assertEquals(3, rows(scene, Kind.FLIGHTS).count { it == "FR24" }); assertEquals(2, rows(scene, Kind.FLIGHTS).count { it == "ADP" })
        // Un chauffeur ne voit ni les noms des autres, ni ce qui reste à vérifier.
        val own = Sample.scene(Sample.json(admin = false))
        assertTrue(rows(own, Kind.LIST).none { "EXEMPLE" in it || "DEMO" in it }); assertTrue(rows(own, Kind.CHECK).isEmpty())
        assertEquals(listOf("Ce widget est réservé aux administrateurs."), texts(show(views(own, Kind.CHECK), null, 340, 220)))
    }

    /** Un bouton par jour, lu à voix haute, et les flèches bornées aux mois reçus. */
    @Test fun days() {
        val month = show(views(Sample.scene(), Kind.MONTH), null, 340, 420)
        val rows = month.findViewById<ViewGroup>(R.id.rows)
        assertEquals(6, rows.childCount)   // les noms des jours, puis cinq semaines
        val tenth = (rows.getChildAt(2) as ViewGroup).getChildAt(2)
        assertEquals("mercredi 10 mars : NAVETTE STADE, TRANSFERT 12 R, SORTIE MUSEE *", tenth.contentDescription); assertTrue(tenth.hasOnClickListeners())
        // Les cases couvrent exactement celles de l'image.
        val grid = month.findViewById<View>(R.id.grid)
        assertEquals(grid.width / 7f, tenth.width.toFloat(), 1f); assertEquals(grid.height, rows.height)
        fun arrows(offset: Int) = show(views(Sample.scene(offset = offset), Kind.MONTH), null, 340, 420).let { v -> listOf(R.id.prev, R.id.next).map { v.findViewById<View>(it).visibility == View.VISIBLE } }
        assertEquals(listOf(listOf(false, true), listOf(true, true), listOf(true, false)), listOf(-1, 0, 1).map(::arrows))
        assertEquals("Avril 2027", show(views(Sample.scene(offset = 1), Kind.MONTH), null, 340, 420).findViewById<TextView>(R.id.title).text)
        val week = show(views(Sample.scene(offset = 3), Kind.WEEK), null, 340, 380)
        assertEquals("29 mars – 4 avr.", week.findViewById<TextView>(R.id.title).text); assertEquals(7, week.findViewById<ViewGroup>(R.id.rows).childCount)
    }

    private fun gallery(name: String) {
        val scene = Sample.scene()
        for (kind in Kind.entries) save("$name-${kind.name.lowercase()}", scene, kind)
        save("$name-month-grand", scene, Kind.MONTH, 400, 620); save("$name-month-petit", scene, Kind.MONTH, 260, 250); save("$name-month-mai", Sample.scene(offset = 1), Kind.MONTH)
        save("$name-week-petit", scene, Kind.WEEK, 260, 220); save("$name-week-grand", scene, Kind.WEEK, 400, 560)
        save("$name-next-petit", scene, Kind.NEXT, 160, 160); save("$name-next-bas", scene, Kind.NEXT, 340, 80)
        save("$name-search-haut", scene, Kind.SEARCH, 340, 120); save("$name-shortcuts-petit", scene, Kind.SHORTCUTS, 180, 80)
        val own = Sample.scene(Sample.json(admin = false))
        for (kind in listOf(Kind.MONTH, Kind.WEEK, Kind.LIST, Kind.SHORTCUTS)) save("$name-chauffeur-${kind.name.lowercase()}", own, kind)
        save("$name-ancien", Sample.scene(fetched = Sample.NOW.minusDays(2)), Kind.LIST); save("$name-vide", Sample.scene(Sample.json(missions = emptyList())), Kind.LIST)
        save("$name-deconnecte", Scene(null, false, Sample.NOW, Sample.NOW), Kind.MONTH, 340, 200)
    }

    @Test fun light() = gallery("clair")
    @Test @Config(qualifiers = "fr-w411dp-h890dp-night-xxhdpi") fun dark() = gallery("sombre")
    @Test @Config(sdk = [28]) fun old() { save("ancien-android", Sample.scene(), Kind.MONTH) }
}
