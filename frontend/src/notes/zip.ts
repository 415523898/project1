export interface ZipEntry {
    name: string;
    data: Uint8Array;
}
const encoder = new TextEncoder();
const CRC_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let index = 0; index < 256; index += 1) {
        let value = index;
        for (let bit = 0; bit < 8; bit += 1) {
            value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
        }
        table[index] = value >>> 0;
    }
    return table;
})();
function crc32(data: Uint8Array) {
    let value = 0xffffffff;
    for (const byte of data) {
        value = CRC_TABLE[(value ^ byte) & 0xff]! ^ (value >>> 8);
    }
    return (value ^ 0xffffffff) >>> 0;
}
function dosDateTime(date = new Date()) {
    const year = Math.max(1980, date.getFullYear());
    return {
        time: ((date.getHours() & 0x1f) << 11) |
            ((date.getMinutes() & 0x3f) << 5) |
            ((date.getSeconds() >> 1) & 0x1f),
        date: (((year - 1980) & 0x7f) << 9) |
            (((date.getMonth() + 1) & 0x0f) << 5) |
            (date.getDate() & 0x1f),
    };
}
class ZipWriter {
    private readonly parts: Uint8Array[] = [];
    private length = 0;
    get size() {
        return this.length;
    }
    bytes(value: Uint8Array) {
        this.parts.push(value);
        this.length += value.length;
    }
    u16(value: number) {
        const buffer = new Uint8Array(2);
        new DataView(buffer.buffer).setUint16(0, value, true);
        this.bytes(buffer);
    }
    u32(value: number) {
        const buffer = new Uint8Array(4);
        new DataView(buffer.buffer).setUint32(0, value >>> 0, true);
        this.bytes(buffer);
    }
    output() {
        const output = new Uint8Array(this.length);
        let offset = 0;
        for (const part of this.parts) {
            output.set(part, offset);
            offset += part.length;
        }
        return output;
    }
}
export function zipBytes(entries: ZipEntry[]) {
    const writer = new ZipWriter();
    const { time, date } = dosDateTime();
    const records: Array<{
        name: Uint8Array;
        crc: number;
        size: number;
        offset: number;
    }> = [];
    for (const entry of entries) {
        const name = encoder.encode(entry.name);
        const crc = crc32(entry.data);
        const offset = writer.size;
        writer.u32(0x04034b50);
        writer.u16(20);
        writer.u16(0x0800);
        writer.u16(0);
        writer.u16(time);
        writer.u16(date);
        writer.u32(crc);
        writer.u32(entry.data.length);
        writer.u32(entry.data.length);
        writer.u16(name.length);
        writer.u16(0);
        writer.bytes(name);
        writer.bytes(entry.data);
        records.push({ name, crc, size: entry.data.length, offset });
    }
    const centralOffset = writer.size;
    for (const record of records) {
        writer.u32(0x02014b50);
        writer.u16(20);
        writer.u16(20);
        writer.u16(0x0800);
        writer.u16(0);
        writer.u16(time);
        writer.u16(date);
        writer.u32(record.crc);
        writer.u32(record.size);
        writer.u32(record.size);
        writer.u16(record.name.length);
        writer.u16(0);
        writer.u16(0);
        writer.u16(0);
        writer.u16(0);
        writer.u32(0);
        writer.u32(record.offset);
        writer.bytes(record.name);
    }
    const centralSize = writer.size - centralOffset;
    writer.u32(0x06054b50);
    writer.u16(0);
    writer.u16(0);
    writer.u16(records.length);
    writer.u16(records.length);
    writer.u32(centralSize);
    writer.u32(centralOffset);
    writer.u16(0);
    return writer.output();
}
export function buildZip(entries: ZipEntry[]) {
    return new Blob([zipBytes(entries) as BlobPart], { type: 'application/zip' });
}
export function safeArchiveName(value: string, fallback = '未命名笔记') {
    const cleaned = Array.from(value)
        .map((char) => (char.codePointAt(0)! < 32 ? '_' : char))
        .join('')
        .replace(/[\\/:*?"<>|]/g, '_')
        .replace(/^\.+/, '')
        .trim()
        .slice(0, 80);
    return cleaned || fallback;
}
