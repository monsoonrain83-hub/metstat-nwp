"""Exercise a real Chromium download with generated local PNGs, no network."""
import base64
import binascii
import struct
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

def chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', binascii.crc32(tag + data))

def png(width, height, rgb):
    line = b'\x00' + bytes(rgb) * width
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(line * height))
            + chunk(b'IEND', b''))

def data_uri(raw):
    return 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')

def main():
    # Generate different images so a stale original cannot pass after an update.
    national = png(3000, 3412, (235, 245, 255))
    zoomed = png(1500, 1706, (18, 25, 49))
    helper_path = Path(__file__).with_name('seasonal_png_link_review.js')
    with sync_playwright() as pw, TemporaryDirectory() as tmp:
        browser = pw.chromium.launch()
        context = browser.new_context(accept_downloads=True)
        context.route('http://**/*', lambda r: r.abort())
        context.route('https://**/*', lambda r: r.abort())
        page = context.new_page()
        page.set_content('<main><img id="rendered" alt="Test raster"></main>')
        page.add_script_tag(path=str(helper_path))
        page.evaluate("""async src => {
          window.CA_T = (fa, en) => en;
          const img=document.querySelector('#rendered'); img.src=src; await img.decode();
          document.querySelector('main').append(
            caForecastPngLink(img, 'Rain anomaly — Dey 1405', true),
            caForecastPngLink(img, 'Rain anomaly — Dey 1405', false));
        }""", data_uri(national))
        overlay=page.get_by_role('link', name='Save PNG', exact=True)
        footer=page.get_by_role('link', name='Save map as PNG', exact=True)
        assert overlay.get_attribute('aria-disabled') == 'false'
        for i, control in enumerate((overlay, footer)):
            with page.expect_download(timeout=10000) as file:
                control.click()
            down=file.value
            assert down.suggested_filename=='metstat_Rain_anomaly_Dey_1405.png'
            target=Path(tmp)/f'full_{i}.png'
            down.save_as(str(target))
            assert down.failure() is None and target.read_bytes()==national
        page.evaluate("""async src => {const img=document.querySelector('#rendered');img.src=src;await img.decode();}""", data_uri(zoomed))
        assert overlay.get_attribute('href') == data_uri(zoomed)
        with page.expect_download(timeout=10000) as file:
            overlay.click()
        out=Path(tmp)/'zoomed.png'
        file.value.save_as(str(out))
        assert out.read_bytes()==zoomed
        browser.close()
    print('Three real Chromium PNG downloads verified with matching bytes, including replacement after zoom.')

if __name__ == '__main__':
    main()
