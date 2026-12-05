"""OpenAI-compatible image generation and reference-image edit requests."""
import base64
import json
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QTimer, QUrl
from PySide6.QtGui import QImageReader
from PySide6.QtNetwork import QHttpMultiPart, QHttpPart, QNetworkReply, QNetworkRequest

from .assistant_client import PendingRequest, endpoint, endpoint_origin
from .i18n import tr


def image_endpoint(address, *, edit=False):
    url = QUrl(endpoint(address, "openai"))
    path = url.path(QUrl.ComponentFormattingOption.FullyEncoded).removesuffix("/chat/completions")
    for suffix in ("/images/generations", "/images/edits"):
        path = path.removesuffix(suffix)
    url.setPath(path + ("/images/edits" if edit else "/images/generations"), QUrl.ParsingMode.StrictMode)
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


def generate(network, address, model, secret, prompt, reference, done):
    request = QNetworkRequest(QUrl(image_endpoint(address, edit=reference is not None)))
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
    if secret:
        request.setRawHeader(b"Authorization", ("Bearer " + secret).encode())
    fields = {"model": model, "prompt": prompt}
    if reference is None:
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        reply = network.post(request, QByteArray(json.dumps(fields).encode()))
    else:
        body = QHttpMultiPart(QHttpMultiPart.ContentType.FormDataType)
        for name, value in fields.items():
            part = QHttpPart()
            part.setRawHeader(b"Content-Disposition", f'form-data; name="{name}"'.encode())
            part.setBody(value.encode())
            body.append(part)
        image = QBuffer()
        image.open(QIODevice.OpenModeFlag.WriteOnly)
        if not reference.save(image, "PNG"):
            raise ValueError(tr("无法编码参考图。"))
        part = QHttpPart()
        part.setRawHeader(b"Content-Disposition", b'form-data; name="image"; filename="preview.png"')
        part.setRawHeader(b"Content-Type", b"image/png")
        part.setBody(image.data())
        body.append(part)
        reply = network.post(request, body)
        body.setParent(reply)
    job = PendingRequest()
    limit = 64 * 1024 * 1024

    def watch(current, *, download=False):
        job.reply = current
        timer = QTimer(current, singleShot=True, interval=180000)
        timer.timeout.connect(current.abort)
        timer.start()
        current.downloadProgress.connect(lambda received, _: current.abort() if received > limit else None)

        def finished():
            timer.stop()
            try:
                if current.error() != QNetworkReply.NetworkError.NoError:
                    status = current.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                    raise ValueError(tr("请求失败（{reason}）", reason=status or int(current.error().value)))
                raw = current.readAll()
                if raw.size() > limit:
                    raise ValueError(tr("生图结果无效。"))
                if not download:
                    item = json.loads(bytes(raw))["data"][0]
                    if item.get("b64_json"):
                        raw = QByteArray(base64.b64decode(item["b64_json"], validate=True))
                    else:
                        url = item["url"]
                        origin = endpoint_origin(url)
                        if origin[0] != "https" and origin != endpoint_origin(address):
                            raise ValueError(tr("请输入完整的接口地址。"))
                        fetch = QNetworkRequest(QUrl(url))
                        fetch.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                           QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
                        watch(network.get(fetch), download=True)
                        return
                buffer = QBuffer()
                buffer.setData(raw)
                buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                reader = QImageReader(buffer)
                size = reader.size()
                if size.isEmpty() or size.width() * size.height() > 40_000_000:
                    raise ValueError(tr("生图结果无效。"))
                result = reader.read()
                if result.isNull():
                    raise ValueError(tr("生图结果无效。"))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
                done(None, str(exc))
            else:
                done(result, "")
            finally:
                current.deleteLater()
        current.finished.connect(finished)

    watch(reply)
    return job
