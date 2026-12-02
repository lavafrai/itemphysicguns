import java.util.Properties

plugins {
    id("fabric-loom") version "1.10.5"
    kotlin("jvm") version "2.1.21"
}

val shared = rootDir.resolve("../../src/main")
val commonProperties = Properties().apply {
    rootDir.resolve("../../gradle.properties").inputStream().use(::load)
}
version = commonProperties.getProperty("mod_version")
group = commonProperties.getProperty("mod_group_id")

repositories {
    mavenCentral()
    maven("https://api.modrinth.com/maven") {
        content { includeGroup("maven.modrinth") }
    }
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(17))
}

sourceSets.main {
    java.srcDir(shared.resolve("java"))
    kotlin.srcDir(shared.resolve("kotlin"))
}

loom {
    mixin.defaultRefmapName.set("itemphysicguns.refmap.json")
}

dependencies {
    minecraft("com.mojang:minecraft:1.20.1")
    mappings(loom.officialMojangMappings())
    modImplementation("net.fabricmc:fabric-loader:0.20.1")
    modImplementation("net.fabricmc.fabric-api:fabric-api:0.92.12+1.20.1")
    modImplementation("net.fabricmc:fabric-language-kotlin:1.13.3+kotlin.2.1.21")
    modCompileOnly("maven.modrinth:itemphysic:M4yLedCn")
    modCompileOnly("maven.modrinth:itemphysic-lite:ZoEtecc4")
    modCompileOnly("maven.modrinth:tacz-refabricated:Ma8Cqg9j")
    modCompileOnly("maven.modrinth:vics-point-blank:YSzjIQd7")
}

tasks.processResources {
    from(shared.resolve("resources")) { include("itemphysicguns.mixins.json") }
    inputs.property("version", project.version)
    filesMatching("fabric.mod.json") { expand("version" to project.version) }
}

tasks.register<Copy>("stageCompatibilityJar") {
    from(tasks.remapJar.flatMap { it.archiveFile })
    into(layout.buildDirectory.dir("compatibility"))
    rename { "itemphysicguns.jar" }
}
