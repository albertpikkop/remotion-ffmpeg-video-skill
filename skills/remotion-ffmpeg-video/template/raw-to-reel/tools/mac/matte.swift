// macOS only. A person matte for every frame of a video, with Apple Vision, on this Mac.
// Nothing is downloaded: Vision and Swift come with macOS and Xcode's command line tools.
//
//   swift tools/mac/matte.swift public/spine.mp4 work/spine.matte [width height]
//
// Writes one 8-bit grey frame per video frame (255 = person) at width x height (default 540x960),
// back to back in one raw file, and <output>.json with the size and frame count for blur_screen.py.
// Use the prepared spine (upright pixels): the file's rotation flag is not applied.
import AVFoundation
import CoreImage
import Foundation
import Vision

func fail(_ message: String) -> Never {
  FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
  exit(1)
}

let args = CommandLine.arguments
guard args.count == 3 || args.count == 5 else {
  fail("usage: swift matte.swift <video> <output.matte> [width height]")
}
let inputURL = URL(fileURLWithPath: args[1])
let outPath = args[2]
let outW = args.count == 5 ? Int(args[3]) ?? 540 : 540
let outH = args.count == 5 ? Int(args[4]) ?? 960 : 960
if FileManager.default.fileExists(atPath: outPath) {
  fail("\(outPath) already exists. Give a new name; nothing is written over.")
}

let asset = AVURLAsset(url: inputURL)
let done = DispatchSemaphore(value: 0)
var loaded: AVAssetTrack?
Task {
  loaded = try? await asset.loadTracks(withMediaType: .video).first
  done.signal()
}
done.wait()
guard let track = loaded else { fail("\(args[1]): no video track") }

let reader: AVAssetReader
do { reader = try AVAssetReader(asset: asset) } catch { fail("cannot read \(args[1]): \(error)") }
let output = AVAssetReaderTrackOutput(
  track: track,
  outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
output.alwaysCopiesSampleData = false
reader.add(output)
guard reader.startReading() else { fail("cannot start reading \(args[1])") }

guard FileManager.default.createFile(atPath: outPath, contents: nil),
  let handle = FileHandle(forWritingAtPath: outPath)
else { fail("cannot write \(outPath)") }

let context = CIContext()
let request = VNGeneratePersonSegmentationRequest()
request.qualityLevel = .accurate
request.outputPixelFormat = kCVPixelFormatType_OneComponent8
let grey = CGColorSpaceCreateDeviceGray()
var bitmap = [UInt8](repeating: 0, count: outW * outH)
var frames = 0

while let sample = output.copyNextSampleBuffer() {
  guard let pixels = CMSampleBufferGetImageBuffer(sample) else { continue }
  do {
    try VNImageRequestHandler(cvPixelBuffer: pixels, options: [:]).perform([request])
  } catch {
    fail("Vision failed on frame \(frames): \(error)")
  }
  guard let mask = request.results?.first?.pixelBuffer else { fail("no matte for frame \(frames)") }
  var image = CIImage(cvPixelBuffer: mask)
  let sx = CGFloat(outW) / image.extent.width
  let sy = CGFloat(outH) / image.extent.height
  image = image.transformed(by: CGAffineTransform(scaleX: sx, y: sy))
  context.render(image, toBitmap: &bitmap, rowBytes: outW, bounds: CGRect(x: 0, y: 0, width: outW, height: outH), format: .L8, colorSpace: grey)
  handle.write(Data(bitmap))
  frames += 1
}
handle.closeFile()
if reader.status == .failed { fail("reading stopped early: \(String(describing: reader.error))") }
let info = "{\"width\": \(outW), \"height\": \(outH), \"frames\": \(frames)}\n"
FileManager.default.createFile(atPath: outPath + ".json", contents: info.data(using: .utf8))
print("matte: \(frames) frames at \(outW)x\(outH) to \(outPath)")
