// Real HDR (HLG, PQ, Dolby Vision) to SDR bt709 conversion through Apple's own video engine.
// ffmpeg's colorspace filter only relabels HDR: skin goes grey and light walls wash out.
//
// Usage:
//   hdr_to_sdr clip  <in> <out.mov> <fps> [start_s] [duration_s]
//   hdr_to_sdr still <in> <out_prefix> <t1> [t2 ...]      writes <out_prefix>_1.png, _2.png ...
import AVFoundation
import AppKit

struct Failure: Error, CustomStringConvertible {
  let description: String
}

func seconds(_ text: String) throws -> CMTime {
  guard let value = Double(text), value.isFinite, value >= 0 else {
    throw Failure(description: "bad time: \(text)")
  }
  return CMTime(seconds: value, preferredTimescale: 60000)
}

func exportClip(_ args: [String]) async throws {
  guard args.count >= 3, let fps = Int32(args[2]), fps > 0 else {
    throw Failure(description: "clip needs <in> <out.mov> <fps> [start_s] [duration_s]")
  }
  let asset = AVURLAsset(url: URL(fileURLWithPath: args[0]))
  let out = URL(fileURLWithPath: args[1])
  let composition = try await AVMutableVideoComposition.videoComposition(withPropertiesOf: asset)
  composition.colorPrimaries = AVVideoColorPrimaries_ITU_R_709_2
  composition.colorTransferFunction = AVVideoTransferFunction_ITU_R_709_2
  composition.colorYCbCrMatrix = AVVideoYCbCrMatrix_ITU_R_709_2
  composition.frameDuration = CMTime(value: 1, timescale: fps)

  guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetAppleProRes422LPCM) else {
    throw Failure(description: "this Mac cannot export ProRes 422")
  }
  session.videoComposition = composition
  session.metadataItemFilter = AVMetadataItemFilter.forSharing()  // drops location and personal tags
  if args.count >= 5 {
    session.timeRange = CMTimeRange(start: try seconds(args[3]), duration: try seconds(args[4]))
  }
  try await session.export(to: out, as: .mov)
  print("ok \(Int(composition.renderSize.width))x\(Int(composition.renderSize.height))")
}

func exportStills(_ args: [String]) async throws {
  guard args.count >= 3 else { throw Failure(description: "still needs <in> <out_prefix> <t1> [t2 ...]") }
  let generator = AVAssetImageGenerator(asset: AVURLAsset(url: URL(fileURLWithPath: args[0])))
  generator.appliesPreferredTrackTransform = true
  generator.requestedTimeToleranceBefore = .zero
  generator.requestedTimeToleranceAfter = .zero
  if #available(macOS 15.0, *) { generator.dynamicRangePolicy = .forceSDR }
  for (index, text) in args[2...].enumerated() {
    let image = try await generator.image(at: try seconds(text)).image
    guard
      let space = CGColorSpace(name: CGColorSpace.itur_709),
      let context = CGContext(
        data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: 0,
        space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
    else { throw Failure(description: "cannot draw the frame at \(text)") }
    context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
    guard
      let flat = context.makeImage(),
      let png = NSBitmapImageRep(cgImage: flat).representation(using: .png, properties: [:])
    else { throw Failure(description: "cannot write the frame at \(text)") }
    try png.write(to: URL(fileURLWithPath: "\(args[1])_\(index + 1).png"))
  }
  print("ok \(args.count - 2) stills")
}

@main struct Main {
  static func main() async {
    let args = Array(CommandLine.arguments.dropFirst())
    do {
      switch args.first {
      case "clip": try await exportClip(Array(args.dropFirst()))
      case "still": try await exportStills(Array(args.dropFirst()))
      default: throw Failure(description: "expected clip or still")
      }
    } catch {
      FileHandle.standardError.write(Data("hdr_to_sdr: \(error)\n".utf8))
      exit(1)
    }
  }
}
