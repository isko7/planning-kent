package com.kenttransports.planning

import java.time.LocalDate
import java.time.LocalDateTime

/** Missions inventées, au format de /appli/widgets.json. */
object Sample {
    val NOW: LocalDateTime = LocalDateTime.parse("2027-03-10T10:20")   // un mercredi
    private val TODAY: LocalDate = NOW.toLocalDate()
    private val DRIVERS = listOf(Triple(1, "DEMO Alix", "#0f9aa7"), Triple(2, "EXEMPLE Sam", "#b85c0a"), Triple(3, "MODELE Lou", "#1f8a5a"), Triple(4, "TEST Noa", "#f2c14e"))
    private val NAMES = listOf("NAVETTE STADE", "26CIRCUIT", "VISITE CHATEAU", "TRANSFERT 12 R", "SORTIE MUSEE", "CIRCUIT NORD A")

    fun mission(id: Int, name: String, driver: Int, day: LocalDate, start: String = "", end: String = "", more: String = ""): String {
        val (_, who, color) = DRIVERS[driver - 1]
        val hours = (if (start.isEmpty()) "" else ""","start":"$start"""") + if (end.isEmpty()) "" else ""","end":"$end""""
        return """{"id":$id,"name":"$name","driver_id":$driver,"driver":"$who","surname":"${who.substringBefore(" ")}","color":"$color","date":"$day"$hours,"url":"/missions/$id"$more}"""
    }

    fun flight(number: String, icon: String, time: String, adp: Boolean = true) = ""","flight":{"number":"$number","icon":"$icon","time":"$time","city":"Exempleville","url":"/suivi-vol/?mode=vol&numero=${number.replace(" ", "")}",
        "fr24":"/suivi-vol/fr24/${number.replace(" ", "")}/$TODAY/signature"${if (adp) ""","adp":"https://www.parisaeroport.fr/fr/passagers/vols/vol-arrivee/cdg?cKey=20270310XX++1234CDG+XXX"""" else ""}}"""

    private val near = listOf(
        mission(1, "NAVETTE STADE", 1, TODAY, "06:30", "12:45", ""","vehicle":"AA-123-AA","place":"Exempleville, 1 rue de l'Exemple""""),
        mission(2, "TRANSFERT 12 R", 2, TODAY, "14:15", "19:00", ""","vehicle":"BB-456-BB","place":"Exempleville, 2 rue de l'Exemple","check":["Pas envoyée au chauffeur"]""" + flight("XX 1234", "🛬", "16:40")),
        mission(3, "SORTIE MUSEE", 3, TODAY, more = ""","draft":true,"check":["Brouillon","Sans véhicule","Sans horaire"]"""),
        mission(4, "26CIRCUIT", 4, TODAY.plusDays(1), "05:00", "23:30", ""","vehicle":"CC-789-CC","place":"Exempleville""""),
        mission(5, "CIRCUIT NORD A", 1, TODAY.plusDays(1), "22:00", "02:15", ""","night":true,"check":["Sans véhicule"]""" + flight("XX 567", "🛫", "23:55", adp = false)),
        mission(6, "VISITE CHATEAU", 1, TODAY.plusDays(2), "08:00", "18:00", ""","vehicle":"AA-123-AA"""" + flight("YY 89", "🛬", "09:10")))

    /** Du mois précédent au mois suivant, plus ou moins chargé selon les jours. */
    private fun around() = generateSequence(LocalDate.parse("2027-02-01")) { it.plusDays(1) }.takeWhile { it <= LocalDate.parse("2027-05-02") }
        .filter { it < TODAY || it > TODAY.plusDays(2) }.flatMap { day ->
            List(listOf(1, 3, 0, 2, 5, 1, 0)[(day.dayOfYear * 3) % 7]) { i ->
                mission(day.dayOfYear * 10 + i, NAMES[(day.dayOfYear + i) % 6], (day.dayOfYear + i) % 4 + 1, day, "%02d:15".format(6 + 3 * i), "%02d:45".format(8 + 3 * i))
            }
        }.toList()

    fun json(admin: Boolean = true, planning: Boolean = true, missions: List<String> = near + around(), token: String = ""): String {
        val shown = if (admin) missions else missions.filter { "\"driver_id\":1," in it }
        val drivers = if (admin) DRIVERS.joinToString(",") { (id, name, color) -> """{"id":$id,"name":"$name","color":"$color"}""" } else ""
        val alerts = if (admin) """{"text":"2 contrôles techniques à faire","url":"/vehicules/"}""" else ""
        return """{"version":1,"account":{"id":1,"name":"Alix DEMO","admin":$admin,"planning":$planning},"from":"2027-02-01","to":"2027-05-02",
            "drivers":[$drivers],"missions":[${if (planning) shown.joinToString(",") else ""}],"alerts":[$alerts]${if (token.isEmpty()) "" else ""","token":"$token""""}}"""
    }

    fun scene(json: String = json(), now: LocalDateTime = NOW, driver: Int = 0, offset: Int = 0, fetched: LocalDateTime = now) = Scene(Planning.parse(json), true, now, fetched, driver, offset)
}
