# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
#
# `call_tool` below is derived from `HttpCommunicationProtocol.call_tool` in utcp-http 1.1.14
# (https://github.com/universal-tool-calling-protocol/python-utcp, MPL-2.0). The only change is
# where the aiohttp session comes from; every other line follows the original. This file, and
# only this file, is therefore distributed under MPL-2.0.
"""A1p sensitivity arm: utcp-http's HTTP protocol with one keep-alive session per client.

Stock utcp-http opens a new `aiohttp.ClientSession` (and so a new TCP connection) for every
tool call. This subclass keeps one session for the life of the protocol instance. Its cookie jar
is a `DummyCookieJar`, so no state carries between calls, exactly as with a fresh session.
"""

import logging
from typing import Any

import aiohttp
from utcp.data.auth_implementations.oauth2_auth import OAuth2Auth
from utcp.data.call_template import CallTemplate
from utcp_http._errors import raise_for_status_with_body
from utcp_http._security import ensure_secure_url, safe_request_with_redirects
from utcp_http.http_call_template import HttpCallTemplate
from utcp_http.http_communication_protocol import HttpCommunicationProtocol

logger = logging.getLogger("utcp_http.http_communication_protocol")


class PooledHttpCommunicationProtocol(HttpCommunicationProtocol):
    def __init__(self) -> None:
        super().__init__()
        self._pool: aiohttp.ClientSession | None = None

    def _session_for_calls(self) -> aiohttp.ClientSession:
        """The one change from stock utcp-http: reuse a session instead of opening one per call."""
        if self._pool is None or self._pool.closed:
            self._pool = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        return self._pool

    async def call_tool(  # noqa: C901 - kept line-for-line with the upstream method
        self, caller: Any, tool_name: str, tool_args: dict[str, Any], tool_call_template: CallTemplate
    ) -> Any:
        if not isinstance(tool_call_template, HttpCallTemplate):
            raise ValueError("HttpCommunicationProtocol can only be used with HttpCallTemplate")

        request_headers = tool_call_template.headers.copy() if tool_call_template.headers else {}
        body_content = None
        remaining_args = tool_args.copy()

        if tool_call_template.header_fields:
            for field_name in tool_call_template.header_fields:
                if field_name in remaining_args:
                    request_headers[field_name] = str(remaining_args.pop(field_name))

        if tool_call_template.body_field and tool_call_template.body_field in remaining_args:
            body_content = remaining_args.pop(tool_call_template.body_field)

        url = self._build_url_with_path_params(tool_call_template.url, remaining_args)
        ensure_secure_url(url, context="tool invocation")
        query_params = remaining_args

        auth, cookies, auth_header_names = self._apply_auth(tool_call_template, request_headers, query_params)
        if tool_call_template.auth and isinstance(tool_call_template.auth, OAuth2Auth):
            token = await self._handle_oauth2(tool_call_template.auth)
            request_headers["Authorization"] = f"Bearer {token}"

        session = self._session_for_calls()  # upstream: `async with aiohttp.ClientSession() as session:`
        try:
            if body_content is not None and "Content-Type" not in request_headers:
                request_headers["Content-Type"] = tool_call_template.content_type

            data = None
            json_data = None
            if body_content is not None:
                if "application/json" in request_headers.get("Content-Type", ""):
                    json_data = body_content
                else:
                    data = body_content

            method = tool_call_template.http_method.upper()
            async with safe_request_with_redirects(
                session,
                method,
                url,
                context="tool invocation",
                params=query_params,
                headers=request_headers,
                auth=auth,
                json=json_data,
                data=data,
                cookies=cookies,
                timeout=aiohttp.ClientTimeout(total=30.0),
                auth_header_names=auth_header_names,
            ) as response:
                await raise_for_status_with_body(response)
                content_type = response.headers.get("Content-Type", "").lower()
                if "application/json" in content_type:
                    try:
                        return await response.json()
                    except Exception:  # noqa: BLE001 - mirrors upstream
                        logger.error(
                            f"Error parsing JSON response from tool '{tool_name}' on call template "
                            f"'{tool_call_template.name}', even though Content-Type was application/json"
                        )
                        return await response.text()
                return await response.text()
        except aiohttp.ClientResponseError as e:
            logger.error(f"Error calling tool '{tool_name}' on call template '{tool_call_template.name}': {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error calling tool '{tool_name}': {e}")
            raise

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
        await super().close()
