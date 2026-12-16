import { ActionIcon, Group, Modal, Stack, Text, ThemeIcon } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { IconQuestionMark } from "@tabler/icons-react";

export type HelpFlowStep = {
  title: string;
  detail: string;
};

type Props = {
  title: string;
  steps: HelpFlowStep[];
  note?: string;
};

export function FunctionHelp({ title, steps, note }: Props) {
  const [opened, { open, close }] = useDisclosure(false);
  return (
    <>
      <ActionIcon
        variant="subtle"
        color="gray"
        size="sm"
        radius="xl"
        aria-label={title}
        onClick={open}
      >
        <IconQuestionMark size={16} />
      </ActionIcon>
      <Modal opened={opened} onClose={close} title={title} centered size="md">
        <Stack gap="md">
          {steps.map((step, index) => (
            <Group key={step.title} align="flex-start" wrap="nowrap" gap="sm">
              <ThemeIcon variant="light" color="violet" size="sm" radius="xl">
                {index + 1}
              </ThemeIcon>
              <Stack gap={2}>
                <Text size="sm" fw={600}>
                  {step.title}
                </Text>
                <Text size="sm" c="dimmed">
                  {step.detail}
                </Text>
              </Stack>
            </Group>
          ))}
          {note ? (
            <Text size="sm" c="dimmed">
              {note}
            </Text>
          ) : null}
        </Stack>
      </Modal>
    </>
  );
}
