"""Send one real current CDSS and SBSS file; verify FTP receipt and readback.

Run in the backend working directory with its normal PYTHONPATH. Uses the
existing production builders and credentials without printing credentials.
No values, status bits, or measurement times are synthesized or overridden.
"""
import io
from ftplib import FTP, error_perm
from pymongo import MongoClient
from services import last_value_reporting as realtime
from services import env_status_reporting as status


class VerifiedFTP(FTP):
    def storbinary(self, cmd, source, blocksize=8192, callback=None, rest=None):
        raw = source.read()
        source.seek(0)
        assert not raw.startswith(b"\xef\xbb\xbf")
        content = raw.decode("utf-8")
        assert content.endswith("~||")
        response = super().storbinary(cmd, source, blocksize, callback, rest)
        print("DESTINATION", self.pwd())
        print("FILE", cmd.removeprefix("STOR "))
        print("FTP_RECEIPT", response)
        print("DATA_ROWS", len(content.split("~")) - 2)
        received = io.BytesIO()
        try:
            self.retrbinary("RETR " + cmd.removeprefix("STOR "), received.write)
        except error_perm as error:
            print("READBACK_UNAVAILABLE", str(error))
        else:
            assert received.getvalue() == raw, "Remote data differs"
            print("READBACK byte-for-byte match")
        return response


if __name__ == "__main__":
    database = MongoClient("localhost", 27017, serverSelectionTimeoutMS=5000).kuangshan
    realtime.FTP = status.FTP = VerifiedFTP
    realtime.upload_once(database, "environment")
    status.upload_once()
