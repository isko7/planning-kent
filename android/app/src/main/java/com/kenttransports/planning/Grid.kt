package com.kenttransports.planning

import android.content.Context
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.text.StaticLayout
import android.text.TextPaint
import android.text.TextUtils
import java.time.LocalDate
import java.time.YearMonth
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/** Dessin des calendriers du mois et de la semaine : une image, sur laquelle le widget pose un bouton invisible par jour. */
class Grid(context: Context, private val w: Float, private val h: Float, night: Boolean) {
    private val themed = context.createConfigurationContext(Configuration(context.resources.configuration).apply {
        uiMode = uiMode and Configuration.UI_MODE_NIGHT_MASK.inv() or if (night) Configuration.UI_MODE_NIGHT_YES else Configuration.UI_MODE_NIGHT_NO
    })
    private val scale = context.resources.displayMetrics.density.coerceAtMost(2.5f)   // au-delà, l'image pèse sans que cela se voie
    val bitmap: Bitmap = Bitmap.createBitmap((w * scale).toInt().coerceAtLeast(1), (h * scale).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
    private val canvas = Canvas(bitmap).apply { scale(scale, scale) }   // tout le reste est en dp

    private val ink = color(R.color.text)
    private val muted = color(R.color.muted)
    private val faint = color(R.color.faint)
    private val red = color(R.color.accent)
    private val rule = Paint().apply { color = color(R.color.line); strokeWidth = 1f / scale * 1.5f }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val chip = TextPaint(TEXT).apply { typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD) }
    private val text = TextPaint(TEXT)

    private fun color(id: Int) = themed.getColor(id)

    /** Une ligne par semaine, une colonne par jour ; dans chaque case, le nom des missions. */
    fun month(month: YearMonth, today: LocalDate, missions: List<Mission>): Grid {
        val weeks = weeks(month)
        val byDay = missions.groupBy { it.date }
        val col = w / 7
        val row = (h - HEAD) / weeks.size
        chip.textSize = (col * .2f).coerceIn(8.2f, 11f)
        val line = chip.textSize * 1.16f
        for (i in 0..6) center(DAYS[i], col * i + col / 2, HEAD - 6, 10.5f, if (i == 6) red else muted, bold = true)
        weeks.forEachIndexed { r, monday ->
            val top = HEAD + row * r
            canvas.drawLine(0f, top, w, top, rule)
            for (i in 0..6) {
                val day = monday.plusDays(i.toLong())
                val left = col * i
                if (i > 0) canvas.drawLine(left, top, left, top + row, rule)
                number(day, left + col / 2, top + 11, 11.5f, if (YearMonth.from(day) != month) faint else if (i == 6) red else ink, day == today)
                chips(byDay[day].orEmpty(), left + 2, top + 21.5f, col - 4, row - 22.5f, line)
            }
        }
        return this
    }

    /** Les missions d'une case, sur deux lignes chacune si elles tiennent toutes ainsi, sinon sur une ; puis « +2 ». */
    private fun chips(missions: List<Mission>, x: Float, top: Float, width: Float, height: Float, line: Float) {
        if (missions.isEmpty()) return
        fun layouts(lines: Int) = missions.map { wrap(it, width - 5, lines) }
        fun tall(l: List<StaticLayout>) = l.sumOf { (it.lineCount * line + 3 + GAP).toDouble() }.toFloat() - GAP
        val two = layouts(2)
        val all = if (tall(two) <= height) two else layouts(1)
        val more = 10f
        var shown = all.size
        while (shown > 0 && tall(all.take(shown)) > height - if (shown < all.size) more else 0f) shown--
        var y = top
        for (i in 0 until shown) {
            val tall = all[i].lineCount * line + 3
            block(missions[i].color, x, y, width, tall)
            draw(all[i], x + 2.5f, y + 1.5f, line)
            y += tall + GAP
        }
        if (shown < all.size) center("+${all.size - shown}", x + width / 2, y + 7.5f, 8.8f, muted, bold = true)
    }

    /** Une ligne par jour ; les missions l'une après l'autre, avec leur heure. */
    fun week(monday: LocalDate, today: LocalDate, missions: List<Mission>, names: Boolean): Grid {
        val byDay = missions.groupBy { it.date }
        val row = h / 7
        chip.textSize = 10.5f
        val tall = 17f
        for (i in 0..6) {
            val day = monday.plusDays(i.toLong())
            val top = row * i
            canvas.drawLine(0f, top, w, top, rule)
            val color = if (i == 6) red else ink
            if (row >= 36) {
                center(DAYS[i], LABEL / 2, top + row / 2 - 6, 10.5f, if (i == 6) red else muted, bold = true)
                number(day, LABEL / 2, top + row / 2 + 8, 13f, color, day == today)
            } else {
                center("${DAYS[i]} ${day.dayOfMonth}", LABEL / 2, top + row / 2 + 4, 10.5f, if (day == today) red else color, bold = true)
            }
            flow(byDay[day].orEmpty(), LABEL, top, w - LABEL - 8, row, tall, names)
        }
        return this
    }

    private fun flow(missions: List<Mission>, left: Float, top: Float, width: Float, row: Float, tall: Float, names: Boolean) {
        if (missions.isEmpty()) return
        val lines = ((row - 4 + GAP) / (tall + GAP)).toInt().coerceAtLeast(1)
        class Box(val mission: Mission, val text: String, val x: Float, val line: Int, val width: Float)
        val boxes = mutableListOf<Box>()
        var x = 0f
        var line = 0
        for ((i, m) in missions.withIndex()) {
            val full = listOfNotNull(m.start?.format(HM), m.label, m.surname.takeIf { names && it.isNotEmpty() }?.let { "· $it" }).joinToString(" ")
            var wide = (chip.measureText(full) + 10).coerceAtMost(width)
            if (x > 0 && x + wide > width) { x = 0f; line++ }
            val last = line == lines - 1 && i < missions.size - 1   // il faut encore la place de « +2 »
            if (line >= lines) break
            if (last && x + wide > width - 24) wide = (width - 24 - x).takeIf { it > 70 } ?: break
            boxes += Box(m, TextUtils.ellipsize(full, chip, wide - 9, TextUtils.TruncateAt.END).toString(), x, line, wide)
            x += wide + GAP + 1
        }
        val used = (boxes.maxOfOrNull { it.line } ?: 0) + 1
        val start = top + (row - used * (tall + GAP) + GAP) / 2
        for (b in boxes) {
            val y = start + b.line * (tall + GAP)
            block(b.mission.color, left + b.x, y, b.width, tall)
            chip.color = on(b.mission.color)
            canvas.drawText(b.text, left + b.x + 5, y + tall / 2 + chip.textSize * .36f, chip)
        }
        if (boxes.size < missions.size) {
            val end = boxes.lastOrNull()
            center("+${missions.size - boxes.size}", left + (end?.let { it.x + it.width } ?: 0f) + 12, start + (used - 1) * (tall + GAP) + tall / 2 + 4, 10.5f, muted, bold = true)
        }
    }

    // ---------------------------------------------------------------- éléments
    /** Nom d'une mission. Un mot un peu trop long est resserré plutôt que coupé. */
    private fun wrap(mission: Mission, width: Float, lines: Int): StaticLayout {
        val label = mission.label
        val paint = TextPaint(chip).apply { color = on(mission.color) }
        val widest = if (lines == 1) paint.measureText(label) else label.split(" ").maxOf(paint::measureText)
        val room = width.toInt().coerceAtLeast(8)
        val tight = (room - .5f) / widest
        if (tight in .78f..1f) paint.textScaleX = tight
        return StaticLayout.Builder.obtain(label, 0, label.length, paint, room).setMaxLines(lines).setEllipsize(TextUtils.TruncateAt.END)
            .setIncludePad(false).build()
    }

    /** Lignes posées une à une : leur écart ne dépend pas de la police du téléphone. */
    private fun draw(layout: StaticLayout, x: Float, y: Float, line: Float) {
        for (i in 0 until layout.lineCount) {
            canvas.save()
            canvas.translate(x, y + line * i + (line - chip.textSize) / 2 + chip.textSize * .86f - layout.getLineBaseline(i))
            canvas.clipRect(-1f, layout.getLineTop(i).toFloat(), layout.width + 2f, layout.getLineBottom(i).toFloat())
            layout.draw(canvas)
            canvas.restore()
        }
    }

    private fun block(color: Int, x: Float, y: Float, width: Float, height: Float) {
        fill.color = color
        canvas.drawRoundRect(RectF(x, y, x + width, y + height), 3f, 3f, fill)
        chip.color = on(color)
    }

    private fun number(day: LocalDate, x: Float, y: Float, size: Float, color: Int, today: Boolean) {
        if (today) {
            fill.color = ink
            canvas.drawCircle(x, y, size * .84f, fill)
        }
        center(day.dayOfMonth.toString(), x, y + size * .36f, size, if (today) color(R.color.card) else color, bold = true)
    }

    private fun center(label: String, x: Float, baseline: Float, size: Float, color: Int, bold: Boolean) {
        text.textSize = size
        text.color = color
        text.typeface = if (bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        text.textAlign = Paint.Align.CENTER
        canvas.drawText(label, x, baseline, text)
    }

    companion object {
        const val HEAD = 20f      // noms des jours, vue du mois
        const val LABEL = 46f     // jour, vue de la semaine
        private const val GAP = 2f
        private const val TEXT = Paint.ANTI_ALIAS_FLAG or Paint.SUBPIXEL_TEXT_FLAG or Paint.LINEAR_TEXT_FLAG   // mesures exactes malgré l'agrandissement
        private val DAYS = listOf("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim")
        val HM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm", Locale.FRANCE)

        /** Lundis des semaines qui couvrent le mois. */
        fun weeks(month: YearMonth): List<LocalDate> {
            val first = monday(month.atDay(1))
            val count = ChronoUnit.WEEKS.between(first, monday(month.atEndOfMonth())) + 1
            return List(count.toInt()) { first.plusWeeks(it.toLong()) }
        }

        fun monday(day: LocalDate): LocalDate = day.minusDays(day.dayOfWeek.value - 1L)

        /** Texte lisible sur la couleur d'un chauffeur. */
        fun on(color: Int) = if (Color.luminance(color) > .42f) 0xFF17181C.toInt() else Color.WHITE
    }
}
