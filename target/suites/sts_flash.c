/*
 * Generic flash tests. Each runs once per entry in your STS_FLASHES table.
 * `addr` defaults to the chip's test_addr (a scratch area you choose).
 *
 *   flash.id      JEDEC ID == jedec
 *   flash.read    read a block, report CRC / first bytes  (safe)
 *   flash.erase   erase one sector, check it reads 0xFF   (destructive)
 *   flash.write   write bytes you give, read them back    (destructive)
 *   flash.rw      erase + write pattern + verify + CRC     (destructive)
 *   flash.speed   write/read throughput                   (destructive, slow)
 */
#include "sts.h"
#include <string.h>

#define NEED(fn) do { if (!f->fn) { sts_set_msg(ctx, #fn " not set in STS_FLASHES"); return STS_SKIP; } } while (0)
#define CHUNK 256

static uint32_t crc32_update(uint32_t c, const uint8_t *d, size_t n)
{
    c = ~c;
    while (n--) {
        c ^= *d++;
        for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}

static uint32_t addr_arg(sts_ctx_t *ctx, const sts_flash_t *f)
{
    return sts_arg_given(ctx, "addr") ? sts_arg_u32(ctx, "addr") : f->test_addr;
}

static uint32_t sector_of(const sts_flash_t *f, uint32_t a)
{
    return f->sector ? a - (a % f->sector) : a;
}

STS_FLASH_TEST(flash_id, "flash.id", "", "id_match==1", 100, 0, "Read JEDEC ID and compare to jedec")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(read_id);
    uint32_t id = 0;
    STS_CHECK_OK(f->read_id(&id));
    sts_val_u32(ctx, "jedec", id);
    sts_val_u32(ctx, "expected", f->jedec);
    sts_val_u32(ctx, "id_match", f->jedec ? id == f->jedec : (id != 0 && id != 0xFFFFFFu && id != 0xFFFFFFFFu));
    return STS_PASS;
}

STS_FLASH_TEST(flash_read, "flash.read", "addr:u32=auto, len:u32=256", "bytes>=1",
               500, 0, "Read a block (safe): CRC, first bytes, blank or not")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(read);
    uint32_t addr = addr_arg(ctx, f), len = sts_arg_u32(ctx, "len");
    if (len < 1 || len > 65536) len = 256;
    uint8_t buf[CHUNK], head[16];
    uint32_t crc = 0, non_ff = 0;
    for (uint32_t off = 0; off < len; off += CHUNK) {
        size_t n = (len - off) < CHUNK ? (len - off) : CHUNK;
        STS_CHECK_OK(f->read(addr + off, buf, n));
        if (off == 0) memcpy(head, buf, n < 16 ? n : 16);
        for (size_t i = 0; i < n; i++) non_ff += buf[i] != 0xFF;
        crc = crc32_update(crc, buf, n);
    }
    sts_val_u32(ctx, "addr", addr);
    sts_val_u32(ctx, "bytes", len);
    sts_val_hex(ctx, "first", head, len < 16 ? len : 16);
    sts_val_u32(ctx, "crc", crc);
    sts_val_u32(ctx, "blank", non_ff == 0);
    return STS_PASS;
}

STS_FLASH_TEST(flash_erase, "flash.erase", "addr:u32=auto", "blank_errors==0",
               3000, STS_F_DESTRUCTIVE, "Erase one sector and check it reads back 0xFF")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(erase); NEED(read);
    uint32_t a = sector_of(f, addr_arg(ctx, f)), sz = f->sector ? f->sector : 4096;
    STS_CHECK_OK(f->erase(a));
    uint8_t buf[CHUNK];
    uint32_t bad = 0;
    for (uint32_t off = 0; off < sz; off += CHUNK) {
        STS_CHECK_OK(f->read(a + off, buf, CHUNK));
        for (size_t i = 0; i < CHUNK; i++) bad += buf[i] != 0xFF;
    }
    sts_val_u32(ctx, "sector", a);
    sts_val_u32(ctx, "blank_errors", bad);
    return STS_PASS;
}

STS_FLASH_TEST(flash_write, "flash.write", "addr:u32=auto, data:hex=a55a0ff0c33c9669, erase:u32=1",
               "mismatch==0", 3000, STS_F_DESTRUCTIVE,
               "Write the bytes you give, read them back (erase=0 skips the sector erase)")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(write); NEED(read);
    uint32_t addr = addr_arg(ctx, f);
    uint8_t data[64], back[64];
    size_t n = sts_arg_hex(ctx, "data", data, sizeof data);
    STS_REQUIRE(n > 0, "data must be hex bytes, e.g. data=deadbeef");
    if (sts_arg_u32(ctx, "erase")) { NEED(erase); STS_CHECK_OK(f->erase(sector_of(f, addr))); }
    STS_CHECK_OK(f->write(addr, data, n));
    STS_CHECK_OK(f->read(addr, back, n));
    uint32_t bad = 0;
    for (size_t i = 0; i < n; i++) bad += data[i] != back[i];
    sts_val_u32(ctx, "addr", addr);
    sts_val_hex(ctx, "read_back", back, n);
    sts_val_u32(ctx, "mismatch", bad);
    return STS_PASS;
}

STS_FLASH_TEST(flash_rw, "flash.rw", "addr:u32=auto, len:u32=4096, seed:u32=0xA5",
               "blank_errors==0; mismatch==0; crc_match==1", 5000, STS_F_DESTRUCTIVE,
               "Full round trip: erase, check blank, write pattern, verify, CRC")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(erase); NEED(write); NEED(read);
    uint32_t addr = addr_arg(ctx, f), len = sts_arg_u32(ctx, "len");
    uint8_t seed = (uint8_t)sts_arg_u32(ctx, "seed"), buf[CHUNK];
    uint32_t sz = f->sector ? f->sector : 4096;
    if (len < 1 || len > 65536) len = 4096;
    uint32_t blank = 0, bad = 0, crc_w = 0, crc_r = 0;

    for (uint32_t s = sector_of(f, addr); s < addr + len; s += sz) STS_CHECK_OK(f->erase(s));
    for (uint32_t off = 0; off < len; off += CHUNK) {
        size_t n = (len - off) < CHUNK ? (len - off) : CHUNK;
        STS_CHECK_OK(f->read(addr + off, buf, n));
        for (size_t i = 0; i < n; i++) blank += buf[i] != 0xFF;
    }
    for (uint32_t off = 0; off < len; off += CHUNK) {
        size_t n = (len - off) < CHUNK ? (len - off) : CHUNK;
        for (size_t i = 0; i < n; i++) buf[i] = (uint8_t)((off + i) * 7u) ^ seed;
        crc_w = crc32_update(crc_w, buf, n);
        STS_CHECK_OK(f->write(addr + off, buf, n));
    }
    for (uint32_t off = 0; off < len; off += CHUNK) {
        size_t n = (len - off) < CHUNK ? (len - off) : CHUNK;
        STS_CHECK_OK(f->read(addr + off, buf, n));
        for (size_t i = 0; i < n; i++) bad += buf[i] != (((uint8_t)((off + i) * 7u)) ^ seed);
        crc_r = crc32_update(crc_r, buf, n);
    }
    sts_val_u32(ctx, "blank_errors", blank);
    sts_val_u32(ctx, "mismatch", bad);
    sts_val_u32(ctx, "crc", crc_r);
    sts_val_u32(ctx, "crc_match", crc_w == crc_r);
    return STS_PASS;
}

STS_FLASH_TEST(flash_speed, "flash.speed", "addr:u32=auto, kib:u32=64", "write_kbps>=100; read_kbps>=1000",
               20000, STS_F_DESTRUCTIVE | STS_F_SLOW, "Write/read throughput (logging budget)")
{
    const sts_flash_t *f = sts_flash(ctx);
    NEED(erase); NEED(write); NEED(read);
    uint32_t addr = sector_of(f, addr_arg(ctx, f)), kib = sts_arg_u32(ctx, "kib");
    uint32_t sz = f->sector ? f->sector : 4096;
    uint8_t buf[CHUNK];
    memset(buf, 0x5A, sizeof buf);
    for (uint32_t s = 0; s < kib * 1024u; s += sz) STS_CHECK_OK(f->erase(addr + s));
    uint32_t t0 = sts_port_millis();
    for (uint32_t off = 0; off < kib * 1024u; off += CHUNK) STS_CHECK_OK(f->write(addr + off, buf, CHUNK));
    uint32_t tw = sts_port_millis() - t0;
    t0 = sts_port_millis();
    for (uint32_t off = 0; off < kib * 1024u; off += CHUNK) STS_CHECK_OK(f->read(addr + off, buf, CHUNK));
    uint32_t tr = sts_port_millis() - t0;
    sts_val_u32(ctx, "write_kbps", tw ? (kib * 1000u) / tw : 99999u);
    sts_val_u32(ctx, "read_kbps",  tr ? (kib * 1000u) / tr : 99999u);
    return STS_PASS;
}
