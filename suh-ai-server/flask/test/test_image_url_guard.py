"""이미지 URL 로 내부 주소에 접속할 수 없어야 함 (내부 접속은 관리 키 검사를 거치지 않음)"""
from unittest import mock

import pytest

from util import common_util


@pytest.mark.parametrize('url', ['http://127.0.0.1:5000/x', 'http://localhost/x', 'http://[::1]/x',
                                 'http://10.0.0.1/x', 'http://[::ffff:127.0.0.1]/x', 'http://0.0.0.0/x'])
def test_internal_address_is_never_requested(url):
    with mock.patch.object(common_util.requests, 'get') as get, pytest.raises(ValueError):
        common_util.download_image_from_url(url)
    get.assert_not_called()


def test_redirect_to_internal_address_is_refused():
    redirect = mock.Mock(is_redirect=True, headers={'Location': 'http://127.0.0.1:5000/x'})
    with mock.patch.object(common_util.requests, 'get', return_value=redirect) as get, pytest.raises(ValueError):
        common_util.download_image_from_url('http://93.184.215.14/a.png')
    assert get.call_count == 1
