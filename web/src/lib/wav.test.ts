import { downsample, encodeWav, rms } from "@/lib/wav";

describe("wav", () => {
  it("makes a 16 kHz mono 16-bit WAV", async () => {
    const wav = encodeWav(new Float32Array([0, 1, -1, 0.5]));
    expect(wav.type).toBe("audio/wav");
    const v = new DataView(await wav.arrayBuffer());
    const tag = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => v.getUint8(at + i)));
    expect([tag(0), tag(8), tag(36)]).toEqual(["RIFF", "WAVE", "data"]);
    expect([v.getUint16(22, true), v.getUint32(24, true), v.getUint16(34, true)]).toEqual([1, 16000, 16]);
    expect(v.getUint32(40, true)).toBe(8);
    expect([v.getInt16(46, true), v.getInt16(48, true)]).toEqual([32767, -32768]);
  });

  it("averages down to 16 kHz and measures loudness", () => {
    const out = downsample(new Float32Array([1, 1, 1, 0, 0, 0]), 48000);
    expect(Array.from(out)).toEqual([1, 0]);
    expect(rms(new Float32Array([0.5, -0.5]))).toBeCloseTo(0.5);
  });
});
