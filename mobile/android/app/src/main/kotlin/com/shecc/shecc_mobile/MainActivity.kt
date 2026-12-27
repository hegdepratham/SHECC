package com.shecc.shecc_mobile

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.File
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    private val channelName = "shecc/stockfish"
    private val executor = Executors.newSingleThreadExecutor()

    private var sfProcess: Process? = null
    private var sfWriter: BufferedWriter? = null
    private var sfReader: BufferedReader? = null
    private var nnueFilePath: String? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, channelName)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "isAvailable" -> {
                        val bin = File(applicationInfo.nativeLibraryDir, "libstockfish.so")
                        result.success(bin.exists() && bin.canExecute())
                    }
                    "stop" -> {
                        executor.execute {
                            resetEngine()
                            runOnUiThread { result.success(true) }
                        }
                    }
                    "analyse" -> {
                        val fen = call.argument<String>("fen") ?: ""
                        val depth = call.argument<Int>("depth") ?: 10
                        val multipv = call.argument<Int>("multipv") ?: 1
                        val movetime = call.argument<Int>("movetime") ?: 400
                        executor.execute {
                            try {
                                val res = runAnalyse(fen, depth, multipv, movetime)
                                runOnUiThread { result.success(res) }
                            } catch (e: Exception) {
                                resetEngine()
                                runOnUiThread {
                                    result.error("SF13_ERROR", e.message ?: "Stockfish 13 failed", null)
                                }
                            }
                        }
                    }
                    else -> result.notImplemented()
                }
            }
    }

    private fun ensureNnueExtracted(): String {
        nnueFilePath?.let { return it }
        val outFile = File(filesDir, "nn-62ef826d1a6d.nnue")
        if (!outFile.exists() || outFile.length() < 10_000_000L) {
            assets.open("flutter_assets/assets/stockfish/nn-62ef826d1a6d.nnue").use { input ->
                outFile.outputStream().use { output ->
                    input.copyTo(output)
                }
            }
        }
        nnueFilePath = outFile.absolutePath
        return outFile.absolutePath
    }

    private fun ensureEngineStarted() {
        val proc = sfProcess
        if (proc != null && proc.isAlive) return

        val bin = File(applicationInfo.nativeLibraryDir, "libstockfish.so")
        if (!bin.exists()) {
            throw IllegalStateException("libstockfish.so not found in ${bin.absolutePath}")
        }
        val evalPath = ensureNnueExtracted()
        val p = ProcessBuilder(bin.absolutePath)
            .redirectErrorStream(true)
            .start()
        val w = BufferedWriter(OutputStreamWriter(p.outputStream))
        val r = BufferedReader(InputStreamReader(p.inputStream))

        sfProcess = p
        sfWriter = w
        sfReader = r

        sendLine("uci")
        waitForPrefix("uciok")
        sendLine("setoption name Threads value 1")
        sendLine("setoption name Hash value 16")
        sendLine("setoption name Use NNUE value true")
        sendLine("setoption name EvalFile value $evalPath")
        sendLine("isready")
        waitForPrefix("readyok")
    }

    private fun resetEngine() {
        try {
            sfWriter?.let {
                it.write("quit")
                it.newLine()
                it.flush()
                it.close()
            }
            sfReader?.close()
            sfProcess?.destroy()
        } catch (_: Exception) {
        }
        sfWriter = null
        sfReader = null
        sfProcess = null
    }

    private fun sendLine(line: String) {
        val w = sfWriter ?: throw IllegalStateException("Engine stdin closed")
        w.write(line)
        w.newLine()
        w.flush()
    }

    private fun waitForPrefix(prefix: String) {
        val r = sfReader ?: throw IllegalStateException("Engine stdout closed")
        while (true) {
            val line = r.readLine() ?: throw IllegalStateException("Stockfish terminated unexpectedly")
            if (line.startsWith(prefix)) return
        }
    }

    private fun runAnalyse(fen: String, depth: Int, multipv: Int, movetime: Int): Map<String, Any> {
        ensureEngineStarted()
        val r = sfReader ?: throw IllegalStateException("Engine stdout closed")

        sendLine("setoption name MultiPV value ${multipv.coerceIn(1, 3)}")
        sendLine("position fen $fen")
        sendLine("go depth ${depth.coerceIn(1, 18)} movetime ${movetime.coerceIn(50, 5000)}")

        val bestByPv = HashMap<Int, Map<String, Any>>()
        var maxDepth = 0

        while (true) {
            val line = r.readLine() ?: throw IllegalStateException("Stockfish terminated mid-search")
            if (line.startsWith("info ") && line.contains(" score ") && line.contains(" pv ")) {
                val tokens = line.split(" ")
                val pvIdx = tokens.indexOf("pv")
                if (pvIdx == -1 || pvIdx + 1 >= tokens.size) continue
                val firstMove = tokens[pvIdx + 1]

                var mpv = 1
                val mpvPos = tokens.indexOf("multipv")
                if (mpvPos != -1 && mpvPos + 1 < tokens.size) {
                    mpv = tokens[mpvPos + 1].toIntOrNull() ?: 1
                }

                var d = 0
                val dPos = tokens.indexOf("depth")
                if (dPos != -1 && dPos + 1 < tokens.size) {
                    d = tokens[dPos + 1].toIntOrNull() ?: 0
                }
                if (d > maxDepth) maxDepth = d

                var scoreCp = 0.0
                var isMate = false
                val scPos = tokens.indexOf("score")
                if (scPos != -1 && scPos + 2 < tokens.size) {
                    val kind = tokens[scPos + 1]
                    val rawVal = tokens[scPos + 2].toIntOrNull() ?: 0
                    if (kind == "mate") {
                        isMate = true
                        scoreCp = if (rawVal >= 0) (10000.0 - rawVal * 10.0) else (-10000.0 - rawVal * 10.0)
                    } else {
                        scoreCp = rawVal.toDouble()
                    }
                }
                bestByPv[mpv] = mapOf(
                    "multipv" to mpv,
                    "uci" to firstMove,
                    "cp" to scoreCp,
                    "is_mate" to isMate,
                    "depth" to d,
                )
            } else if (line.startsWith("bestmove ")) {
                val bestMove = line.split(" ").getOrNull(1) ?: ""
                val linesList = bestByPv.entries.sortedBy { it.key }.map { it.value }
                return mapOf(
                    "bestmove" to bestMove,
                    "depth" to maxDepth,
                    "lines" to linesList,
                )
            }
        }
    }

    override fun onStop() {
        resetEngine()
        super.onStop()
    }

    override fun onDestroy() {
        resetEngine()
        executor.shutdownNow()
        super.onDestroy()
    }
}
