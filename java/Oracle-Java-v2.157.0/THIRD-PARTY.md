# Oracle Java v2.156.0 third-party components

## Typefaces

Oracle bundles the original font files for offline use. The app loads them in its own process and browser pages.

- [Chakra Petch](https://github.com/google/fonts/tree/main/ofl/chakrapetch) by Cadson Demak, regular and semibold. [SIL Open Font License](web/assets/fonts/OFL-chakrapetch.txt)
- [Share Tech Mono](https://github.com/google/fonts/tree/main/ofl/sharetechmono) by Carrois Apostrophe, regular. [SIL Open Font License](web/assets/fonts/OFL-sharetechmono.txt)

## Libraries

- [Gson 2.11.0](https://github.com/google/gson/tree/gson-parent-2.11.0) uses the [Apache License 2.0](LICENSE-PDFBox.txt). The first section of the linked file contains the Apache License.
- [Apache PDFBox 2.0.35](https://pdfbox.apache.org/) includes additional components described in the [license file](LICENSE-PDFBox.txt) and [notices](NOTICE-PDFBox.txt).

The source build verifies the libraries against the SHA-256 digests in `Build.ps1`. The Windows ZIP includes the two library JARs. Java, model weights and the inference engine are installed separately.
