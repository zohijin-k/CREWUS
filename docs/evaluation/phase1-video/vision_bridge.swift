// Local-only OCR bridge for macOS Vision. No network, no access request, no capture.
import Foundation
import AVFoundation
import Vision
import CoreGraphics
import ImageIO

struct Response: Codable {
    struct Candidate: Codable { let text: String; let confidence: Float }
    let observations: [[Candidate]]
    let error: String?
}

// Phase 5: optional `--languages ko-KR,en-US` (default en-US, the Phase 1 behaviour) so broadcast team names
// and set labels written in Hangul can be read. Still local-only.
var languages = ["en-US"]
if let i = CommandLine.arguments.firstIndex(of: "--languages"), i + 1 < CommandLine.arguments.count {
    let wanted = CommandLine.arguments[i + 1].split(separator: ",").map(String.init).filter { !$0.isEmpty }
    if !wanted.isEmpty { languages = wanted }
}

func recognize(_ encoded: String) -> Response {
    guard let data = Data(base64Encoded: encoded),
          let imageSource = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(imageSource, 0, nil) else {
        return Response(observations: [], error: "invalid_image")
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = languages
    request.usesLanguageCorrection = false
    do {
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        return Response(observations: (request.results ?? []).map { observation in
            observation.topCandidates(3).map { Response.Candidate(text: $0.string, confidence: $0.confidence) }
        }, error: nil)
    } catch {
        let err = error as NSError
        return Response(observations: [], error: "recognition_failed:\(err.domain):\(err.code)")
    }
}

if CommandLine.arguments.contains("--camera-status") {
    // Read status only; never triggers a permission request or captures a frame.
    let value = AVCaptureDevice.authorizationStatus(for: .video)
    let status: String
    switch value {
    case .authorized: status = "authorized"
    case .denied: status = "denied"
    case .notDetermined: status = "not_determined"
    case .restricted: status = "restricted"
    @unknown default: status = "unknown"
    }
    print(status)
    exit(0)
}

let decoder = JSONDecoder()
let encoder = JSONEncoder()
while let line = readLine() {
    do {
        let input = try decoder.decode([String].self, from: Data(line.utf8))
        let output = try encoder.encode(input.map(recognize))
        FileHandle.standardOutput.write(output)
        FileHandle.standardOutput.write(Data([10]))
    } catch {
        FileHandle.standardOutput.write(Data("[]\n".utf8))
    }
}
