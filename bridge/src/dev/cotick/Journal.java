package dev.cotick;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import static java.nio.charset.StandardCharsets.UTF_8;
import static java.nio.file.StandardOpenOption.*;

/** Only commands and their small receipts use synchronous file I/O on a client tick. */
final class Journal {
    static final Path DIR = Path.of("bridge");
    static final String SESSION = System.getProperty("cotick.session");
    static final long PID = ProcessHandle.current().pid();
    static final Gson JSON = new GsonBuilder().disableHtmlEscaping().create();
    static final List<Map<String,Object>> pending = new ArrayList<>();
    static final ArrayBlockingQueue<Map<String,Object>> queue = new ArrayBlockingQueue<>(256);
    static volatile Throwable failed;
    static volatile boolean closing;
    static long dropped, serverDropped;
    static final ArrayBlockingQueue<Map<String,Object>> serverQueue = new ArrayBlockingQueue<>(512);
    static final Thread writer = new Thread(Journal::write, "CoTick telemetry");
    static final Thread serverWriter = new Thread(Journal::writeServer, "CoTick integrated ticks");

    static {
        writer.setDaemon(true);
        writer.start();
        serverWriter.setDaemon(true);
        serverWriter.start();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            closing = true;
            try { writer.join(2000); serverWriter.join(2000); } catch (InterruptedException ignored) {}
        }, "CoTick drain"));
    }

    static Map<String,Object> event(String kind, String note) {
        var row = base();
        row.put("kind", kind);
        row.put("note", note);
        pending.add(row);
        return row;
    }

    static Map<String,Object> base() {
        var row = identity();
        row.put("tick", Bridge.tick);
        row.put("mode", Bridge.mode.name());
        row.put("epoch", Bridge.epoch);
        return row;
    }

    static Map<String,Object> identity() {
        var row = new LinkedHashMap<String,Object>();
        row.put("session", SESSION);
        row.put("pid", PID);
        row.put("ms", System.currentTimeMillis());
        row.put("monoNs", System.nanoTime());
        return row;
    }

    static void enqueue(Map<String,Object> row) {
        if (!pending.isEmpty()) row.put("events", List.copyOf(pending));
        row.put("dropped", dropped);
        if (queue.offer(row)) pending.clear();
        else dropped++;
    }

    static void server(Map<String,Object> row) {
        row.put("dropped",serverDropped);
        if (!serverQueue.offer(row)) serverDropped++;
    }

    static void writeServer() { drain("server",serverQueue,false); }
    static void write() { drain("ticks",queue,true); }

    static void drain(String name, ArrayBlockingQueue<Map<String,Object>> source, boolean client) {
        int segment = 0, rows = 0;
        try (var events = client ? Files.newBufferedWriter(DIR.resolve("events.jsonl"), UTF_8, CREATE_NEW, WRITE) : null) {
            while (!closing || !source.isEmpty()) {
                Path part = segment(name, segment);
                try (var out = Files.newBufferedWriter(part, UTF_8, CREATE_NEW, WRITE)) {
                    if (segment >= 6) {
                        try { Files.deleteIfExists(segment(name, segment - 6)); }
                        catch (IOException heldOpen) { System.err.println("[CoTick] retained busy segment"); }
                    }
                    while (!closing || !source.isEmpty()) {
                        var data = source.poll(100, TimeUnit.MILLISECONDS);
                        if (data == null) continue;
                        if (client && data.get("events") instanceof List<?> list) {
                            for (Object e : list) events.write(JSON.toJson(e) + "\n");
                            events.flush();
                        }
                        out.write(JSON.toJson(data) + "\n");
                        out.flush();
                        if (++rows == 20000) { rows=0; segment++; break; }
                    }
                }
            }
        } catch (Throwable error) {
            failed = error;
            System.err.println("[CoTick] telemetry stopped: " + error);
        }
    }

    static Path segment(String name, int index) {
        return DIR.resolve(String.format(Locale.ROOT, "%s-%06d.jsonl", name,index));
    }

    static JsonObject receive(String slot) {
        Path path = DIR.resolve(slot + ".json");
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return null;
        try {
            if (Files.size(path) > 4096) { Files.delete(path); event("invalid", "size"); return null; }
            String text = Files.readString(path);
            Files.delete(path);
            var obj = JsonParser.parseString(text).getAsJsonObject();
            if (SESSION.equals(obj.get("session").getAsString()) &&
                obj.get("id").getAsString().matches("[a-f0-9]{32}") &&
                obj.get("op").getAsString().matches("[a-z]{2,12}")) return obj;
            event("invalid", "session/id/op");
        } catch (IOException race) {
            // A busy file is retried next tick. It must be removed before execution.
        } catch (RuntimeException malformed) { event("invalid", "json"); }
        return null;
    }

    static void receipt(JsonObject obj, String result) {
        var ack = base();
        String id = obj.get("id").getAsString();
        ack.put("id", id);
        ack.put("op", obj.get("op").getAsString());
        ack.put("result", result);
        try {
            Path temp = DIR.resolve("ack/" + id + ".tmp");
            Files.writeString(temp, JSON.toJson(ack), UTF_8, CREATE_NEW, WRITE);
            Files.move(temp, DIR.resolve("ack/" + id + ".json"), StandardCopyOption.ATOMIC_MOVE);
        } catch (IOException e) {
            System.err.println("[CoTick] receipt failed: " + e);
        }
        if (!"ok".equals(result)) event("rejected", ack.get("op") + " " + result);
    }
}
