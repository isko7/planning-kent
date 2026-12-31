package com.kenttransports.planning

import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId

/** Les heures du site sont celles de Paris, où que soit le téléphone. */
val PARIS: ZoneId = ZoneId.of("Europe/Paris")

class Flight(val number: String, val icon: String, val time: String, val city: String, val url: String, val fr24: String, val adp: String)

class Mission(
    val name: String, val draft: Boolean, val driverId: Int, val driver: String, val surname: String, val color: Int, val date: LocalDate,
    val start: LocalTime?, val end: LocalTime?, night: Boolean, val vehicle: String, val place: String, val url: String,
    val flight: Flight?, val check: List<String>,
) {
    /** « * » pour un brouillon, comme sur le site. */
    val label = if (draft) "$name *" else name
    val timed = start != null && end != null

    /** Sans horaire, une mission occupe sa journée. */
    val from: LocalDateTime = date.atTime(start ?: LocalTime.MIN)
    val to: LocalDateTime = if (end == null) date.plusDays(1).atStartOfDay() else date.plusDays(if (night) 1 else 0).atTime(end)
}

class Driver(val id: Int, val name: String)
class Alert(val text: String, val url: String)

/** Réponse de /appli/widgets.json (site : app/widgets.py). */
class Planning(
    val name: String, val admin: Boolean, val allowed: Boolean, val from: LocalDate, val to: LocalDate,
    val drivers: List<Driver>, val missions: List<Mission>, val alerts: List<Alert>,
) {
    /** 0 : tous les chauffeurs. */
    fun of(driver: Int) = if (driver == 0) missions else missions.filter { it.driverId == driver }

    companion object {
        fun parse(json: String): Planning = JSONObject(json).run {
            val account = getJSONObject("account")
            Planning(account.getString("name"), account.getBoolean("admin"), account.getBoolean("planning"),
                LocalDate.parse(getString("from")), LocalDate.parse(getString("to")),
                getJSONArray("drivers").each { Driver(it.getInt("id"), it.getString("name")) },
                getJSONArray("missions").each(::mission),
                getJSONArray("alerts").each { Alert(it.getString("text"), it.getString("url")) })
        }

        private fun mission(o: JSONObject) = Mission(
            o.getString("name"), o.optBoolean("draft"), o.getInt("driver_id"), o.optString("driver"), o.optString("surname"), color(o.optString("color")),
            LocalDate.parse(o.getString("date")), time(o.optString("start")), time(o.optString("end")), o.optBoolean("night"),
            o.optString("vehicle"), o.optString("place"), o.getString("url"),
            o.optJSONObject("flight")?.let { Flight(it.getString("number"), it.optString("icon"), it.optString("time"), it.optString("city"), it.getString("url"), it.optString("fr24"), it.optString("adp")) },
            o.optJSONArray("check")?.let { a -> List(a.length()) { a.getString(it) } } ?: emptyList())

        private fun <T> JSONArray.each(read: (JSONObject) -> T) = List(length()) { read(getJSONObject(it)) }
        private fun time(text: String) = runCatching { LocalTime.parse(text.padStart(5, '0')) }.getOrNull()
        private fun color(text: String) = runCatching { Color.parseColor(text) }.getOrDefault(0xFF4A4B52.toInt())
    }
}
