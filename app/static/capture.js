// The output is silent. Forward the first input channel to the WAV encoder.
class Capture extends AudioWorkletProcessor {
  process(inputs) {
    const samples = inputs[0]?.[0];
    if (samples) this.port.postMessage(samples);
    return true;
  }
}
registerProcessor('capture', Capture);
