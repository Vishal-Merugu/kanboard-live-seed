# Minimal SMTP sink: stores every received message as an .eml file.
import asyncio, os, time, itertools
OUT = os.environ.get("MAIL_DIR", "/mail")
os.makedirs(OUT, exist_ok=True)
counter = itertools.count()

async def handle(reader, writer):
    async def send(line):
        writer.write((line + "\r\n").encode()); await writer.drain()
    await send("220 mailsink ESMTP")
    rcpts, sender = [], ""
    try:
        while True:
            raw = await reader.readline()
            if not raw:
                break
            line = raw.decode(errors="replace").rstrip("\r\n")
            cmd = line[:4].upper()
            if cmd in ("HELO", "EHLO"):
                await send("250 mailsink")
            elif line.upper().startswith("MAIL FROM"):
                sender = line.split(":", 1)[1].strip(); rcpts = []; await send("250 OK")
            elif line.upper().startswith("RCPT TO"):
                rcpts.append(line.split(":", 1)[1].strip().strip("<>")); await send("250 OK")
            elif cmd == "DATA":
                await send("354 End data with <CR><LF>.<CR><LF>")
                body = []
                while True:
                    l = await reader.readline()
                    if not l or l in (b".\r\n", b".\n"):
                        break
                    if l.startswith(b".."):
                        l = l[1:]
                    body.append(l)
                ts = time.time()
                name = "%017.6f-%06d.eml" % (ts, next(counter))
                tmp = os.path.join(OUT, "." + name)
                with open(tmp, "wb") as f:
                    f.write(("X-Sink-Received: %.6f\r\nX-Sink-Rcpt: %s\r\nX-Sink-From: %s\r\n" % (ts, ",".join(rcpts), sender)).encode())
                    f.write(b"".join(body))
                os.rename(tmp, os.path.join(OUT, name))
                await send("250 OK queued")
            elif cmd == "RSET":
                rcpts = []; await send("250 OK")
            elif cmd == "NOOP":
                await send("250 OK")
            elif cmd == "QUIT":
                await send("221 Bye"); break
            elif cmd == "AUTH":
                await send("235 OK")
            else:
                await send("250 OK")
    except Exception:
        pass
    finally:
        writer.close()

async def main():
    srv = await asyncio.start_server(handle, "0.0.0.0", 2525)
    async with srv:
        await srv.serve_forever()

asyncio.run(main())
