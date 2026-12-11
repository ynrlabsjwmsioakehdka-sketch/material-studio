# Third-party notices

## res-downloader

The WeChat player media-getter hook in `core/channels_capture.py` is adapted
from `putyy/res-downloader`, `core/plugins/plugin.qq.com.go` (Apache-2.0).
Source: https://github.com/putyy/res-downloader

Changes: Python implementation, token-authenticated local callback, exact-host
capture scope, temporary constrained certificates, automatic proxy restoration,
and integration with the local task queue. No res-downloader binary is bundled.
The full license is included in `docs/licenses/res-downloader-APACHE-2.0.txt`.

## doubao-nomark

The Doubao image and video parsing adapter is based on techniques from:

- Project: `ihmily/doubao-nomark`
- Source: https://github.com/ihmily/doubao-nomark
- Copyright: Copyright (c) 2026 Hmily
- License: MIT

```text
MIT License

Copyright (c) 2026 Hmily

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```


## wx-video-channel-download

The ISAAC-64 implementation is ported from `pkg/decrypt/decrypt.go` in
https://github.com/oliver-zch/wx-video-channel-download (MIT).
The upstream credits Hanson/WechatSphDecrypt for the algorithm implementation.
The official preview/share API flow was also consulted. No third-party parser service is used.

```text
MIT License

Copyright (c) 2026 oliver

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
