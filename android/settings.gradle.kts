// Copie de Maven Central chez Google, essayée d'abord : Central refuse souvent les machines de GitHub (erreur 429).
pluginManagement { repositories { google(); maven("https://maven-central.storage-download.googleapis.com/maven2/"); mavenCentral(); gradlePluginPortal() } }
dependencyResolutionManagement { repositories { google(); maven("https://maven-central.storage-download.googleapis.com/maven2/"); mavenCentral() } }
rootProject.name = "PlanningKent"
include(":app")
