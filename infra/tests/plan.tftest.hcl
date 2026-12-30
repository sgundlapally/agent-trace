# Plans the whole stack against a fake AWS, so it needs no account.
mock_provider "aws" {}

variables {
  alert_email = "alerts@example.com"
}

run "plan" {
  command = plan

  assert {
    condition     = aws_apigatewayv2_route.api.route_key == "GET /api/{proxy+}"
    error_message = "The public API must be read-only."
  }

  assert {
    condition     = alltrue([for b in aws_s3_bucket_public_access_block.this : b.block_public_policy && b.restrict_public_buckets])
    error_message = "Buckets must stay private."
  }

  assert {
    condition     = toset(flatten(local.functions.api.statements[*].Action)) == toset(["dynamodb:GetItem", "dynamodb:Query"])
    error_message = "The API function must not write."
  }

  assert {
    condition     = aws_cloudfront_cache_policy.api.parameters_in_cache_key_and_forwarded_to_origin[0].query_strings_config[0].query_string_behavior == "all"
    error_message = "Fleet and cost filters need query strings."
  }
}
