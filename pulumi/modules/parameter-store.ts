import * as aws from "@pulumi/aws";
import * as pulumi from "@pulumi/pulumi";

export interface ProviderParameterArns {
  openAiApiKeyArn: pulumi.Output<string>;
  elevenLabsApiKeyArn: pulumi.Output<string>;
  anthropicApiKeyArn: pulumi.Output<string>;
  xaiApiKeyArn: pulumi.Output<string>;
  pexelsApiKeyArn: pulumi.Output<string>;
  firecrawlApiKeyArn: pulumi.Output<string>;
  openSanctionsApiKeyArn: pulumi.Output<string>;
  bflApiKeyArn: pulumi.Output<string>;
  runwayApiKeyArn: pulumi.Output<string>;
  gammaApiKeyArn: pulumi.Output<string>;
  jaakApiEmailArn: pulumi.Output<string>;
  jaakApiPasswordArn: pulumi.Output<string>;
  jaakWebhookSecretArn: pulumi.Output<string>;
  sumaClientIdArn: pulumi.Output<string>;
  sumaClientSecretArn: pulumi.Output<string>;
  resendApiKeyArn: pulumi.Output<string>;
  resendWebhookSecretArn: pulumi.Output<string>;
  whatsappGraphApiTokenArn: pulumi.Output<string>;
  whatsappWebhookVerifyTokenArn: pulumi.Output<string>;
  googleApplicationCredentialsJsonArn: pulumi.Output<string>;
  googleCloudProjectArn: pulumi.Output<string>;
  internalMcpIntrospectTokenArn: pulumi.Output<string>;
  sentryDsnArn: pulumi.Output<string>;
}

export function createProviderParameters(args: {
  namePrefix: string;
  openAiApiKey: pulumi.Input<string>;
  elevenLabsApiKey: pulumi.Input<string>;
  anthropicApiKey: pulumi.Input<string>;
  xaiApiKey: pulumi.Input<string>;
  pexelsApiKey: pulumi.Input<string>;
  firecrawlApiKey: pulumi.Input<string>;
  openSanctionsApiKey: pulumi.Input<string>;
  bflApiKey: pulumi.Input<string>;
  runwayApiKey: pulumi.Input<string>;
  gammaApiKey: pulumi.Input<string>;
  jaakApiEmail: pulumi.Input<string>;
  jaakApiPassword: pulumi.Input<string>;
  jaakWebhookSecret: pulumi.Input<string>;
  sumaClientId: pulumi.Input<string>;
  sumaClientSecret: pulumi.Input<string>;
  whatsappGraphApiToken: pulumi.Input<string>;
  whatsappWebhookVerifyToken: pulumi.Input<string>;
  googleOauthClientId: pulumi.Input<string>;
  googleApplicationCredentialsJson: pulumi.Input<string>;
  googleCloudProject: pulumi.Input<string>;
  internalMcpIntrospectToken: pulumi.Input<string>;
  sentryDsn: pulumi.Input<string>;
  taskExecutionRoleName: pulumi.Input<string>;
}) {
  const basePath = `/${args.namePrefix}/providers`;
  const normalizeSecret = (value: pulumi.Input<string>) =>
    pulumi.output(value).apply((v) => {
      const trimmed = (v ?? "").trim();
      return trimmed.length > 0 ? trimmed : "__UNSET__";
    });

  const openAiApiKey = new aws.ssm.Parameter("openai-api-key-param", {
    name: `${basePath}/OPENAI_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.openAiApiKey),
  });

  const elevenLabsApiKey = new aws.ssm.Parameter("elevenlabs-api-key-param", {
    name: `${basePath}/ELEVENLABS_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.elevenLabsApiKey),
  });

  const anthropicApiKey = new aws.ssm.Parameter("anthropic-api-key-param", {
    name: `${basePath}/ANTHROPIC_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.anthropicApiKey),
  });

  const xaiApiKey = new aws.ssm.Parameter("xai-api-key-param", {
    name: `${basePath}/XAI_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.xaiApiKey),
  });

  const pexelsApiKey = new aws.ssm.Parameter("pexels-api-key-param", {
    name: `${basePath}/PEXELS_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.pexelsApiKey),
  });

  const firecrawlApiKey = new aws.ssm.Parameter("firecrawl-api-key-param", {
    name: `${basePath}/FIRECRAWL_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.firecrawlApiKey),
  });

  const openSanctionsApiKey = new aws.ssm.Parameter("opensanctions-api-key-param", {
    name: `${basePath}/OPEN_SANCTIONS_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.openSanctionsApiKey),
  });

  const bflApiKey = new aws.ssm.Parameter("bfl-api-key-param", {
    name: `${basePath}/BFL_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.bflApiKey),
  });

  const runwayApiKey = new aws.ssm.Parameter("runway-api-key-param", {
    name: `${basePath}/RUNWAY_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.runwayApiKey),
  });

  const gammaApiKey = new aws.ssm.Parameter("gamma-api-key-param", {
    name: `${basePath}/GAMMA_API_KEY`,
    type: "SecureString",
    value: normalizeSecret(args.gammaApiKey),
  });

  const jaakApiEmail = new aws.ssm.Parameter("jaak-api-email-param", {
    name: `${basePath}/JAAK_API_EMAIL`,
    type: "SecureString",
    value: normalizeSecret(args.jaakApiEmail),
  });

  const jaakApiPassword = new aws.ssm.Parameter("jaak-api-password-param", {
    name: `${basePath}/JAAK_API_PASSWORD`,
    type: "SecureString",
    value: normalizeSecret(args.jaakApiPassword),
  });

  const jaakWebhookSecret = new aws.ssm.Parameter("jaak-webhook-secret-param", {
    name: `${basePath}/JAAK_WEBHOOK_SECRET`,
    type: "SecureString",
    value: normalizeSecret(args.jaakWebhookSecret),
  });

  const sumaClientId = new aws.ssm.Parameter("suma-client-id-param", {
    name: `${basePath}/SUMA_CLIENT_ID`,
    type: "SecureString",
    value: normalizeSecret(args.sumaClientId),
  });

  const sumaClientSecret = new aws.ssm.Parameter("suma-client-secret-param", {
    name: `${basePath}/SUMA_CLIENT_SECRET`,
    type: "SecureString",
    value: normalizeSecret(args.sumaClientSecret),
  });

  const resendApiKey = new aws.ssm.Parameter("resend-api-key-param", {
    name: `${basePath}/RESEND_API_KEY`,
    type: "SecureString",
    value: "__UNSET__",
  }, {
    ignoreChanges: ["value"],
  });

  const resendWebhookSecret = new aws.ssm.Parameter("resend-webhook-secret-param", {
    name: `${basePath}/RESEND_WEBHOOK_SECRET`,
    type: "SecureString",
    value: "__UNSET__",
  }, {
    ignoreChanges: ["value"],
  });

  const whatsappGraphApiToken = new aws.ssm.Parameter("whatsapp-graph-api-token-param", {
    name: `${basePath}/WHATSAPP_GRAPH_API_TOKEN`,
    type: "SecureString",
    value: normalizeSecret(args.whatsappGraphApiToken),
  });

  const whatsappWebhookVerifyToken = new aws.ssm.Parameter("whatsapp-webhook-verify-token-param", {
    name: `${basePath}/WHATSAPP_WEBHOOK_VERIFY_TOKEN`,
    type: "SecureString",
    value: normalizeSecret(args.whatsappWebhookVerifyToken),
  });

  const googleOauthClientId = new aws.ssm.Parameter("google-oauth-client-id-param", {
    name: `${basePath}/GOOGLE_OAUTH_CLIENT_ID`,
    type: "String",
    value: normalizeSecret(args.googleOauthClientId),
  });

  const googleApplicationCredentialsJson = new aws.ssm.Parameter("google-application-credentials-json-param", {
    name: `${basePath}/GOOGLE_APPLICATION_CREDENTIALS_JSON`,
    type: "SecureString",
    value: "__UNSET__",
  }, {
    ignoreChanges: ["value"],
  });

  const googleCloudProject = new aws.ssm.Parameter("google-cloud-project-param", {
    name: `${basePath}/GOOGLE_CLOUD_PROJECT`,
    type: "String",
    value: normalizeSecret(args.googleCloudProject),
  });

  const internalMcpIntrospectToken = new aws.ssm.Parameter("internal-mcp-introspect-token-param", {
    name: `${basePath}/INTERNAL_MCP_INTROSPECT_TOKEN`,
    type: "SecureString",
    value: normalizeSecret(args.internalMcpIntrospectToken),
  });

  const sentryDsn = new aws.ssm.Parameter("sentry-dsn-param", {
    name: `${basePath}/SENTRY_DSN`,
    type: "SecureString",
    value: normalizeSecret(args.sentryDsn),
  });

  const parameterArns = [
    openAiApiKey.arn,
    elevenLabsApiKey.arn,
    anthropicApiKey.arn,
    xaiApiKey.arn,
    pexelsApiKey.arn,
    firecrawlApiKey.arn,
    openSanctionsApiKey.arn,
    bflApiKey.arn,
    runwayApiKey.arn,
    gammaApiKey.arn,
    jaakApiEmail.arn,
    jaakApiPassword.arn,
    jaakWebhookSecret.arn,
    sumaClientId.arn,
    sumaClientSecret.arn,
    resendApiKey.arn,
    resendWebhookSecret.arn,
    whatsappGraphApiToken.arn,
    whatsappWebhookVerifyToken.arn,
    googleOauthClientId.arn,
    googleApplicationCredentialsJson.arn,
    googleCloudProject.arn,
    internalMcpIntrospectToken.arn,
    sentryDsn.arn,
  ];

  new aws.iam.RolePolicy("ecs-task-exec-ssm-policy", {
    role: args.taskExecutionRoleName,
    policy: pulumi.all(parameterArns).apply((arns) => JSON.stringify({
      Version: "2012-10-17",
      Statement: [
        {
          Effect: "Allow",
          Action: ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"],
          Resource: arns,
        },
        {
          Effect: "Allow",
          Action: ["kms:Decrypt"],
          Resource: "*",
        },
      ],
    })),
  });

  const providerParameterArns: ProviderParameterArns = {
    openAiApiKeyArn: openAiApiKey.arn,
    elevenLabsApiKeyArn: elevenLabsApiKey.arn,
    anthropicApiKeyArn: anthropicApiKey.arn,
    xaiApiKeyArn: xaiApiKey.arn,
    pexelsApiKeyArn: pexelsApiKey.arn,
    firecrawlApiKeyArn: firecrawlApiKey.arn,
    openSanctionsApiKeyArn: openSanctionsApiKey.arn,
    bflApiKeyArn: bflApiKey.arn,
    runwayApiKeyArn: runwayApiKey.arn,
    gammaApiKeyArn: gammaApiKey.arn,
    jaakApiEmailArn: jaakApiEmail.arn,
    jaakApiPasswordArn: jaakApiPassword.arn,
    jaakWebhookSecretArn: jaakWebhookSecret.arn,
    sumaClientIdArn: sumaClientId.arn,
    sumaClientSecretArn: sumaClientSecret.arn,
    resendApiKeyArn: resendApiKey.arn,
    resendWebhookSecretArn: resendWebhookSecret.arn,
    whatsappGraphApiTokenArn: whatsappGraphApiToken.arn,
    whatsappWebhookVerifyTokenArn: whatsappWebhookVerifyToken.arn,
    googleApplicationCredentialsJsonArn: googleApplicationCredentialsJson.arn,
    googleCloudProjectArn: googleCloudProject.arn,
    internalMcpIntrospectTokenArn: internalMcpIntrospectToken.arn,
    sentryDsnArn: sentryDsn.arn,
  };

  return { providerParameterArns };
}
