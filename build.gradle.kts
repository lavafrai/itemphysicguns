import java.text.SimpleDateFormat
import java.util.Date

plugins {
    eclipse
    idea
    id("net.minecraftforge.gradle") version "[6.0.16,6.2)"
    kotlin("jvm") version "1.9.22"
    kotlin("plugin.serialization") version "1.9.22"
    id("org.parchmentmc.librarian.forgegradle") version "1.+"
    id("org.spongepowered.mixin") version "0.7.+"
}

val editorModDirectory = file(providers.gradleProperty("editorModDir").getOrElse("libs/editor"))

repositories {
    flatDir {
        name = "localEditorMods"
        dirs(editorModDirectory)
        content { includeVersionByRegex("local[.]itemstudio", ".*", "[0-9]+-[0-9]+") }
    }
    maven {
        name = "Kotlin for Forge"
        setUrl("https://thedarkcolour.github.io/KotlinForForge/")
    }

    maven {
        name = "Curse Maven"
        url = uri("https://www.cursemaven.com")
        content {
            includeGroup("curse.maven")
        }
    }
    mavenCentral()
}

val mod_group_id: String by project
val mod_version: String by project
val mod_id: String by project
val mapping_channel: String by project
val mapping_version: String by project

fun getGitCommitHash(): String {
    return try {
        val stdout = providers.exec {
            commandLine("git", "rev-parse", "--short", "HEAD")
        }.standardOutput.asText.get()
        stdout.trim()
    } catch (_: Exception) {
        "unknown"
    }
}

group = mod_group_id
version = "$mod_version-${getGitCommitHash()}"

base {
    archivesName.set(mod_id)
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(17))
    withSourcesJar()
}

sourceSets.main {
    java.srcDir("src/forge/java")
    kotlin.srcDir("src/forge/kotlin")
}

val editor by sourceSets.creating
editor.java.srcDir("src/shared/java")
val worker by sourceSets.creating {
    java.srcDir("src/shared/java")
    compileClasspath += sourceSets.main.get().output + sourceSets.main.get().compileClasspath
    runtimeClasspath += sourceSets.main.get().runtimeClasspath
}
val editorTest by sourceSets.creating {
    compileClasspath += editor.output
    runtimeClasspath += editor.output
}
configurations[editorTest.implementationConfigurationName].extendsFrom(configurations[editor.implementationConfigurationName])

minecraft {
    mappings(mapping_channel, mapping_version)
    copyIdeResources.set(true)

    runs {
        configureEach {
            workingDirectory(project.file("run"))
            property("forge.logging.markers", "REGISTRIES")
            property("forge.logging.console.level", "debug")
            property("mixin.env.remapRefMap", "true")
            property("mixin.env.refMapRemappingFile", "${project.projectDir}/build/createSrgToMcp/output.srg")

            mods {
                create(mod_id) {
                    source(sourceSets.main.get())
                }
            }
        }

        val gameClient = create("client") {
            property("forge.enabledGameTestNamespaces", mod_id)
            jvmArg("-Dgeckolib.disable_examples=true")
        }

        create("workerLaunch") {
            parent(gameClient)
            client(true)
            main("ru.lavafrai.svogame.itemphysicguns.editor.WorkerLaunch")
            workingDirectory(project.file("run/pose-worker"))
            mods.create("itemposeworker").source(worker)
            args("--mixin.config", "itemposeworker.mixins.json", "--width", "640", "--height", "480")
            property("forge.logging.console.level", "info")
        }

        create("server") {
            property("forge.enabledGameTestNamespaces", mod_id)
            args("--nogui")
            jvmArg("-Dgeckolib.disable_examples=true")
        }
    }
}

mixin {
    add(sourceSets.main.get(), "itemphysicguns.refmap.json")
    config("itemphysicguns.mixins.json")
}

dependencies {
    add(editor.implementationConfigurationName, "com.google.code.gson:gson:2.10")
    add(editorTest.implementationConfigurationName, "junit:junit:4.13.2")
    providers.gradleProperty("editorMods").orNull?.split(",")?.map(String::trim)
        ?.filter(String::isNotEmpty)?.forEach { add(worker.runtimeOnlyConfigurationName, fg.deobf(it)) }
    fileTree(editorModDirectory) { include("*.jar") }.files.sortedBy { it.name }.forEach { jar ->
        add(worker.runtimeOnlyConfigurationName, fg.deobf("local.itemstudio:${jar.nameWithoutExtension}:${jar.lastModified()}-${jar.length()}"))
    }
    "minecraft"("net.minecraftforge:forge:${project.property("minecraft_version")}-${project.property("forge_version")}")
    implementation("thedarkcolour:kotlinforforge:4.11.0")
    testImplementation("junit:junit:4.13.2")

    annotationProcessor("org.spongepowered:mixin:0.8.5:processor")

    implementation(fg.deobf("curse.maven:itemphysic-258587:7210045"))
    compileOnly(fg.deobf("curse.maven:itemphysic-lite-270441:6045994"))
    implementation(fg.deobf("curse.maven:creativecore-257814:6383884"))

    implementation(fg.deobf("curse.maven:vics-point-blank-961053:6012485"))
    implementation(fg.deobf("curse.maven:scorched-guns-802940:7232063"))

    // Compile and run against the minimum supported TaCZ release (1.1.6).
    implementation(fg.deobf("curse.maven:timeless-and-classics-zero-1028108:6632240"))

    implementation(fg.deobf("curse.maven:superb-warfare-1218165:7292685"))
    implementation(fg.deobf("curse.maven:geckolib-388172:7025129"))
    implementation(fg.deobf("curse.maven:curios-309927:5680164"))
    implementation(fg.deobf("curse.maven:framework-549225:5911986"))
}

val editorMain = "ru.lavafrai.svogame.itemphysicguns.editor.Studio"
val workerSpec = layout.buildDirectory.file("item-editor/worker.json")
for (sourceSet in listOf(editor, worker, editorTest)) {
    tasks.named<JavaCompile>(sourceSet.compileJavaTaskName) { options.encoding = "UTF-8" }
}

tasks.register<Test>("editorTest") {
    group = "verification"
    description = "Tests pose editing without starting Forge."
    testClassesDirs = editorTest.output.classesDirs
    classpath = editorTest.runtimeClasspath
    useJUnit()
}
tasks.withType<JavaExec>().configureEach {
    if (name == "runWorkerLaunch") {
        dependsOn(editor.classesTaskName)
        classpath(editor.output)
        systemProperty("itemstudio.spec", workerSpec.get().asFile.absolutePath)
        systemProperty("itemstudio.modDir", editorModDirectory.absolutePath)
    }
}
for (taskName in listOf("runItemEditor", "itemEditorCli")) {
    tasks.register<JavaExec>(taskName) {
        group = "item editor"
        dependsOn("runWorkerLaunch", editor.classesTaskName)
        classpath = editor.runtimeClasspath
        mainClass.set(editorMain)
        if (taskName == "itemEditorCli") {
            systemProperty("java.awt.headless", "true")
            args("help")
        }
    }
}

tasks.register<Jar>("itemEditorJar") {
    group = "item editor"
    dependsOn("runWorkerLaunch", editor.classesTaskName)
    archiveFileName.set("item-pose-editor.jar")
    destinationDirectory.set(layout.buildDirectory.dir("item-editor"))
    manifest.attributes("Main-Class" to editorMain)
    from(editor.output)
    from({ configurations[editor.runtimeClasspathConfigurationName].map { zipTree(it) } })
    exclude("META-INF/*.SF", "META-INF/*.RSA", "META-INF/*.DSA", "module-info.class", "META-INF/versions/*/module-info.class")
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
}

tasks.test {
    workingDir = temporaryDir
}

tasks.register<Copy>("stageCompatibilityJar") {
    dependsOn("reobfJar")
    from(tasks.named<Jar>("jar").flatMap { it.archiveFile })
    into(layout.buildDirectory.dir("compatibility"))
    rename { "itemphysicguns.jar" }
}

tasks.withType<ProcessResources> {
    val replaceProperties = mapOf(
            "minecraft_version" to project.property("minecraft_version"),
            "minecraft_version_range" to project.property("minecraft_version_range"),
            "forge_version" to project.property("forge_version"),
            "forge_version_range" to project.property("forge_version_range"),
            "loader_version_range" to project.property("loader_version_range"),
            "mod_id" to mod_id,
            "mod_name" to project.property("mod_name"),
            "mod_license" to project.property("mod_license"),
            "mod_version" to mod_version,
            "mod_authors" to project.property("mod_authors"),
            "mod_description" to project.property("mod_description"),
            "MixinConfigs" to "itemphysicguns.mixins.json",
    )
    inputs.properties(replaceProperties)

    filesMatching(listOf("META-INF/mods.toml", "pack.mcmeta")) {
        expand(replaceProperties)
    }
}

tasks.withType<Jar> {
    manifest {
        attributes(mapOf(
                "Specification-Title" to mod_id,
                "Specification-Vendor" to project.property("mod_authors"),
                "Specification-Version" to "1",
                "Implementation-Title" to project.name,
                "Implementation-Version" to project.version,
                "Implementation-Vendor" to project.property("mod_authors"),
                "Implementation-Timestamp" to SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ").format(Date())
        ))
    }
}
