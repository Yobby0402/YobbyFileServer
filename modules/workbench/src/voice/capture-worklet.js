class VoiceCaptionProcessor extends AudioWorkletProcessor {
  constructor() {
    super()
    this.samples = new Int16Array(16000 * 15)
    this.cursor = 0
    this.position = 0
  }
  process(inputs) {
    const input = inputs[0]?.[0]
    if (input) {
      for (let index = 0; index < input.length; index++) {
        this.position += 16000
        if (this.position >= sampleRate) {
          this.position -= sampleRate
          this.samples[this.cursor++] = Math.max(-1, Math.min(1, input[index])) * 32767
          if (this.cursor === this.samples.length) {
            this.port.postMessage(this.samples.buffer, [this.samples.buffer])
            this.samples = new Int16Array(16000 * 15)
            this.cursor = 0
          }
        }
      }
    }
    return true
  }
}
registerProcessor('voice-caption', VoiceCaptionProcessor)
