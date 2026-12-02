// spellcheck — print the words the macOS system spell checker accepts.
//
//   swiftc -O -module-cache-path "$TMPDIR/mc" spellcheck.swift -o spellcheck
//   printf 'finden\nfnden\n' | ./spellcheck de      # -> finden
//
// Reads one word per line on stdin, writes the accepted ones to stdout.
// Uses NSSpellChecker (no download; every language macOS ships a speller for).
// Must run OUTSIDE the Claude Code Bash sandbox: the spell service is an XPC
// service the sandbox blocks (then every word "passes" and errors are logged).
import AppKit

let lang = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "en"
let sc = NSSpellChecker.shared
guard sc.setLanguage(lang) else {
    FileHandle.standardError.write("language \(lang) not available\n".data(using: .utf8)!)
    exit(2)
}
while let w = readLine() {
    let r = sc.checkSpelling(of: w, startingAt: 0, language: lang, wrap: false,
                             inSpellDocumentWithTag: 0, wordCount: nil)
    if r.location == NSNotFound { print(w) }
}
