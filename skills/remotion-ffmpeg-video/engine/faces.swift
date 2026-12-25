// macOS only. Where faces are in still pictures, with Apple Vision, on this Mac. Nothing is downloaded or sent.
//
//   faces <picture> [picture ...]
//
// Prints one line of JSON per picture: a list of [left, top, right, bottom] in pixels, empty when nobody is there.
import AppKit
import Foundation
import Vision

func fail(_ message: String) -> Never {
  FileHandle.standardError.write(Data("faces: \(message)\n".utf8))
  exit(1)
}

let paths = CommandLine.arguments.dropFirst()
if paths.isEmpty { fail("expected at least one picture") }
for path in paths {
  guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
    let picture = CGImageSourceCreateImageAtIndex(source, 0, nil)
  else { fail("cannot read \(path)") }
  let request = VNDetectFaceRectanglesRequest()
  do { try VNImageRequestHandler(cgImage: picture, options: [:]).perform([request]) } catch { fail("\(path): \(error)") }
  let width = CGFloat(picture.width), height = CGFloat(picture.height)
  let found = (request.results ?? []).map { face -> [Int] in
    let box = face.boundingBox  // counted from the lower left corner, 0 to 1
    return [box.minX * width, (1 - box.maxY) * height, box.maxX * width, (1 - box.minY) * height].map { Int($0.rounded()) }
  }
  guard let line = try? JSONSerialization.data(withJSONObject: found), let text = String(data: line, encoding: .utf8) else { fail("no answer for \(path)") }
  print(text)
}
