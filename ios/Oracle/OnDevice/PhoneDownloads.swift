import Foundation

/// Downloads the iPhone's models with a background download: it carries on while Oracle is in
/// the background or closed, and iOS hands the file over when it is done. Models are kept in
/// Application Support and left out of iCloud backups (they can always be downloaded again).
final class PhoneDownloads: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    /// One download's state, for the list.
    struct Progress: Equatable {
        var received: Int64 = 0
        var total: Int64 = 0
        var fraction: Double {
            total > 0 ? min(1, Double(received) / Double(total)) : 0
        }
    }

    enum Event {
        case progress(String, Progress)
        case finished(String)
        case failed(String, String)
        case cancelled(String)
    }

    static let sessionId = "com.exnihilo34.oracle.models"
    /// Set by the app delegate when iOS wakes Oracle for a finished background download.
    nonisolated(unsafe) static var backgroundCompletion: (() -> Void)?

    static var modelsFolder: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("OnDevice/Models", isDirectory: true)
    }

    static func fileURL(for model: PhoneRules.CatalogModel) -> URL {
        modelsFolder.appendingPathComponent(model.file)
    }

    /// The models that are fully downloaded.
    static func installed() -> Set<String> {
        var found = Set<String>()
        for model in PhoneRules.catalog where FileManager.default.fileExists(atPath: fileURL(for: model).path) {
            found.insert(model.id)
        }
        return found
    }

    /// Events go to this, on the main queue.
    var onEvent: ((Event) -> Void)?

    private var session: URLSession!
    private let lock = NSLock()
    private var resumeData: [String: Data] = [:]
    private var userCancelled: Set<String> = []

    override init() {
        super.init()
        try? FileManager.default.createDirectory(at: PhoneDownloads.modelsFolder, withIntermediateDirectories: true)
        var folder = PhoneDownloads.modelsFolder
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)
        let configuration = URLSessionConfiguration.background(withIdentifier: PhoneDownloads.sessionId)
        configuration.isDiscretionary = false
        configuration.sessionSendsLaunchEvents = true
        // Big files: Wi-Fi only, so a model never eats a mobile data plan by surprise. The
        // download waits for Wi-Fi by itself.
        configuration.allowsCellularAccess = false
        configuration.allowsExpensiveNetworkAccess = false
        session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    /// The downloads still running (after the app was closed and opened again).
    func running() async -> [String] {
        let tasks = await session.allTasks
        return tasks.compactMap { task in
            task.state == .running || task.state == .suspended ? task.taskDescription : nil
        }
    }

    func start(_ model: PhoneRules.CatalogModel) {
        lock.lock()
        let data = resumeData.removeValue(forKey: model.id)
        userCancelled.remove(model.id)
        lock.unlock()
        let task: URLSessionDownloadTask
        if let data {
            task = session.downloadTask(withResumeData: data)
        } else {
            task = session.downloadTask(with: model.url)
        }
        task.taskDescription = model.id
        task.countOfBytesClientExpectsToReceive = model.bytes
        task.resume()
        send(.progress(model.id, Progress(received: 0, total: model.bytes)))
    }

    func cancel(_ id: String) {
        lock.lock()
        userCancelled.insert(id)
        resumeData[id] = nil
        lock.unlock()
        session.getAllTasks { tasks in
            for task in tasks where task.taskDescription == id {
                task.cancel()
            }
        }
    }

    private func send(_ event: Event) {
        DispatchQueue.main.async { [weak self] in
            self?.onEvent?(event)
        }
    }

    // MARK: URLSessionDownloadDelegate

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        guard let id = downloadTask.taskDescription else { return }
        let total = totalBytesExpectedToWrite > 0 ? totalBytesExpectedToWrite : (PhoneRules.model(id)?.bytes ?? 0)
        send(.progress(id, Progress(received: totalBytesWritten, total: total)))
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        // The file must be moved before this returns: iOS deletes it afterwards.
        guard let id = downloadTask.taskDescription, let model = PhoneRules.model(id) else { return }
        if let response = downloadTask.response as? HTTPURLResponse, !(200..<300).contains(response.statusCode) {
            send(.failed(id, "The download didn't work (the server answered \(response.statusCode)). Please try again later."))
            return
        }
        let size = (try? FileManager.default.attributesOfItem(atPath: location.path)[.size] as? Int64) ?? 0
        let header = (try? FileHandle(forReadingFrom: location)).flatMap { handle -> Data? in
            defer { try? handle.close() }
            return try? handle.read(upToCount: 4)
        } ?? Data()
        guard PhoneRules.looksComplete(header: header, size: size, expected: model.bytes) else {
            send(.failed(id, "The downloaded file isn't a complete model. Please try again."))
            return
        }
        let destination = PhoneDownloads.fileURL(for: model)
        do {
            try? FileManager.default.createDirectory(at: PhoneDownloads.modelsFolder, withIntermediateDirectories: true)
            try? FileManager.default.removeItem(at: destination)
            try FileManager.default.moveItem(at: location, to: destination)
            var file = destination
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try? file.setResourceValues(values)
            send(.finished(id))
        } catch {
            send(.failed(id, "The model couldn't be saved on this iPhone. Check that there is free space and try again."))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let id = task.taskDescription, let error else { return }
        let nsError = error as NSError
        lock.lock()
        let byUser = userCancelled.remove(id) != nil
        if !byUser, let data = nsError.userInfo[NSURLSessionDownloadTaskResumeData] as? Data {
            // "Try again" carries on where it stopped.
            resumeData[id] = data
        }
        lock.unlock()
        if byUser || (nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled) {
            send(.cancelled(id))
        } else if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorNotConnectedToInternet {
            send(.failed(id, "No internet connection. The download carries on from where it stopped when you try again."))
        } else {
            send(.failed(id, "The download stopped: \(error.localizedDescription)"))
        }
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        DispatchQueue.main.async {
            PhoneDownloads.backgroundCompletion?()
            PhoneDownloads.backgroundCompletion = nil
        }
    }
}
